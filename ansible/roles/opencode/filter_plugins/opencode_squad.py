"""opencode_squad: derive the opencode-squad roster (squad.json) and routing rules (model_data.json) from the model catalog.

opencode-squad (github.com/GFN-CIS/opencode-squad) turns the `build` agent into an orchestrator ("sarge") and registers one
hidden `grunt-<model>` (edits, shell) and one `drill-<model>` (read-only reviewer) subagent per roster entry. Its roster is
squad.json, one map per role keyed by `provider/model`, so a model has ONE variant per role.

Why a filter: the checks are the point of the feature and deserve unit tests, which Jinja cannot have. The role calls it once
(tasks/main.yaml) from `opencode_squad_roster` (group_vars) and checks the roster against the catalog: the model and its
variant exist, `max` (denied_variants) is never offered, and a worker on the LEAD's provider must be the lead's own model
(every provider, i.e. llama-swap endpoint, serves ONE model at a time: a different one would unload the lead).
The lead (`build`) keeps its default permissions: nothing here renders an `agents` or `permission` block.

Inputs
  roster          {"grunts": [{model, variant?, info?}], "drills": [...]}   model = "provider/model-id"
  endpoints       the `vllm_endpoints` list
  local_models    the opencode-enabled local model list
  lead_model      "provider/model-id" of the lead
  local_provider  provider key of the local models ("desktop")
  denied_variants variants no roster entry may use (default: "max")
"""
import re

try:  # Ansible supplies this; the unit tests run without Ansible
    from ansible.errors import AnsibleFilterError
except ImportError:  # pragma: no cover
    class AnsibleFilterError(Exception):
        pass


def _fail(msg):
    raise AnsibleFilterError("opencode_squad: " + msg)


def _catalog(endpoints, local_models, local_provider):
    """{provider: {model_id: {"variants": set(ids), "name": str}}}"""
    cat = {}
    for ep in endpoints or []:
        provider = ep["provider"]
        cat[provider] = {
            mid: {"variants": {v["id"] for v in spec.get("variants", [])}, "name": spec.get("name", mid)}
            for mid, spec in (ep.get("models") or {}).items()
        }
    if local_provider in cat:
        _fail("provider key '%s' is used by both the local models and vllm_endpoints" % local_provider)
    cat[local_provider] = {
        m["id"]: {
            "variants": {v["id"] for v in m.get("opencode_variants", [])},
            "name": m.get("opencode_name", m.get("name", m["id"])),
        }
        for m in local_models or []
    }
    return cat


def _split(ref, what):
    if "/" not in ref:
        _fail("%s '%s' must look like provider/model-id" % (what, ref))
    return ref.split("/", 1)


def _check_variant(who, variant, denied):
    if variant and variant in denied:
        _fail("%s: variant '%s' is not allowed for the squad (denied: %s)" % (who, variant, ", ".join(sorted(denied))))


def squad_agent_name(model_ref, role):
    """The agent id the plugin gives a roster entry (src/workers.js slugForModel): lower case, runs of other chars -> '-'."""
    return "%s-%s" % (role, re.sub(r"[^a-z0-9]+", "-", str(model_ref).strip().lower()).strip("-"))


def opencode_squad(roster, endpoints, local_models, lead_model, local_provider="desktop", denied_variants=("max",),
                   provider_notes=None):
    """roster = {"grunts": [{model, variant?, info?}, ...], "drills": [...]}  ->  squad.json and the model_data.json rules."""
    denied = set(denied_variants or [])
    cat = _catalog(endpoints, local_models, local_provider)
    lead_provider, lead_mid = _split(lead_model, "lead model")
    if lead_mid not in cat.get(lead_provider, {}):
        _fail("lead model '%s' is not in the %s catalog" % (lead_model, lead_provider))

    out = {"version": 1, "grunts": {}, "drills": {}}
    names, infos = {}, {}
    for key, role in (("grunts", "grunt"), ("drills", "drill")):
        for entry in (roster or {}).get(key) or []:
            ref = entry.get("model") or ""
            provider, mid = _split(ref, "%s model" % role)
            if mid not in cat.get(provider, {}):
                _fail("%s '%s' is not in the %s catalog" % (role, ref, provider))
            variant = entry.get("variant")
            _check_variant("%s '%s'" % (role, ref), variant, denied)
            if variant and variant not in cat[provider][mid]["variants"]:
                _fail("%s '%s': variant '%s' is not defined on that model (has: %s)"
                      % (role, ref, variant, ", ".join(sorted(cat[provider][mid]["variants"])) or "none"))
            if provider == lead_provider and mid != lead_mid:
                _fail("%s '%s' is on the lead's provider '%s' but is not the lead's model '%s': launching it would unload the lead"
                      % (role, ref, lead_provider, lead_model))
            if ref in out[key]:
                _fail("%s '%s' is listed twice (a model has one variant per role)" % (role, ref))
            out[key][ref] = {"variant": variant} if variant else {}
            names.setdefault(ref, []).append(squad_agent_name(ref, role))
            text = " ".join(str(entry.get("info") or "").split())
            if text:
                infos.setdefault(ref, []).append(text)
    if not out["grunts"]:
        _fail("opencode_squad_roster has no grunts: the lead would have nothing to delegate to")
    flat = [n for ns in names.values() for n in ns]
    dup = sorted({n for n in flat if flat.count(n) > 1})
    if dup:
        _fail("two roster entries map to the same agent id: %s" % ", ".join(dup))

    # One `info` per model (model_data.json has no notion of role or variant). The exact agent names go in it: the lead
    # typed `grunt-...-qwen3.8-...` for the registered `grunt-...-qwen3-8-...` once (Harbor, 2026-12-05) and the call failed.
    models = {}
    for ref in names:
        models[ref] = {"info": " ".join(["Agent names, copy them exactly: %s." % ", ".join(names[ref])] + infos.get(ref, []))}

    return {"roster": out, "model_data": {"providers": dict(provider_notes or {}), "models": models}, "agent_names": flat}


def opencode_squad_model_data(existing, desired):
    """Merge the managed fields into the model_data.json the plugin keeps: ours win for `providers` entries we name and for
    each model's `info`; everything else (the plugin's _meta, billing, cache_ttl_seconds, other models) is kept, so a run
    that changes nothing leaves the file as the plugin wrote it (the task compares before it writes)."""
    cur = existing if isinstance(existing, dict) else {}
    merged = dict(cur)
    merged["providers"] = dict(cur.get("providers") or {}, **(desired.get("providers") or {}))
    models = dict(cur.get("models") or {})
    for ref, spec in (desired.get("models") or {}).items():
        models[ref] = dict(models.get(ref) or {}, info=spec["info"])
    merged["models"] = models
    return merged


class FilterModule(object):
    def filters(self):
        return {"opencode_squad": opencode_squad, "opencode_squad_model_data": opencode_squad_model_data}
