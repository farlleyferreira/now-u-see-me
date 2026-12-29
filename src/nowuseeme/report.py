"""Cycle report: every number is computed from the database by code. Missing data renders as '—'."""
from __future__ import annotations

import datetime
import hashlib
import json
import math
import time
import zlib
from collections import defaultdict
from html import escape

from .store import Store

DASH = "—"

LEARNING_KIND = "learning_opportunities"
# key in the stored JSON, pt-BR label (HTML), English label (markdown)
LEARNING_SECTIONS = (
    ("went_well", "O que foi bem", "What went well"),
    ("went_badly", "O que foi mal", "What went poorly"),
    ("recommendations", "O que mudar na próxima demanda", "What to change in the next demand"),
)


def parse_learning(text: str) -> dict:
    """Validate the learning_opportunities JSON: {went_well, went_badly, recommendations} of strings."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("content must be a JSON object")
    out: dict = {}
    for key, _, _ in LEARNING_SECTIONS:
        items = data.get(key)
        if not isinstance(items, list) or not all(isinstance(x, str) and x.strip() for x in items):
            raise ValueError(f"{key} must be a list of non-empty strings")
        out[key] = [x.strip() for x in items]
    return out


def _latest_learning(store: Store, demand_id: str):
    row = store.conn.execute(
        "SELECT data FROM evidence WHERE demand_id=? AND kind=? ORDER BY created_at DESC LIMIT 1",
        (demand_id, LEARNING_KIND)).fetchone()
    if row is None:
        return None
    try:
        return parse_learning(zlib.decompress(row[0]).decode("utf-8"))
    except (ValueError, TypeError, UnicodeDecodeError, zlib.error):  # FINDING-L13
        return None

PHASE_LABELS = {
    "interview": "Entrevista", "prd_review": "Aprovação do PRD", "assessment": "Avaliação",
    "trd_draft": "Rascunho do TRD", "trd_review": "Aprovação do TRD", "planning": "Planejamento",
    "plan_review": "Revisão do plano", "execution": "Execução", "validation": "Validação",
    "summary_review": "Aprovação do resumo", "ready_for_merge": "Pronta para merge",
}
STATUS_LABELS = {"open": "Aberta", "ready_for_merge": "Pronta para merge", "cancelled": "Cancelada"}
TRACK_LABELS = {"standard": "padrão", "reinforced": "reforçada", "lean": "enxuta"}
CLAIM_CATEGORIES = (
    ("verified", "verificadas"), ("contradicted", "contraditórias"), ("unverifiable", "não verificáveis"),
    ("no_evidence", "sem evidência"), ("unchecked", "não checadas"),
)


BANDS_META_KEY = "metrics.expectation_bands"
DENYLIST_META_KEY = "metrics.denylist"
ESTIMATE_TARGETS_META_KEY = "metrics.estimate_targets_s"

# Default expectation bands (#104): every threshold can be overridden in meta without a schema change.
# lower_is_better: value > warn => warn; value > bad => bad.  higher_is_better: value < warn => warn; value < bad => bad.
DEFAULT_EXPECTATION_BANDS = {
    "lead_time_p50_s": {"warn": 8 * 3600, "bad": 24 * 3600, "direction": "lower_is_better"},
    "lead_time_p95_s": {"warn": 24 * 3600, "bad": 72 * 3600, "direction": "lower_is_better"},
    "delivery_frequency_per_week": {"warn": 2.0, "bad": 1.0, "direction": "higher_is_better"},
    "change_failure_rate": {"warn": 0.20, "bad": 0.40, "direction": "lower_is_better"},
    "failed_recovery_time_p50_s": {"warn": 4 * 3600, "bad": 12 * 3600, "direction": "lower_is_better"},
    "fpy": {"warn": 0.80, "bad": 0.50, "direction": "higher_is_better"},
    "touches_per_done_card": {"warn": 3.0, "bad": 6.0, "direction": "lower_is_better"},
}
DEFAULT_ESTIMATE_TARGETS_S = {"low": 2 * 3600, "medium": 8 * 3600, "high": 24 * 3600}

# Size caps (#45): bounded configurability in meta, no unbounded strings/lists.
MAX_BAND_ENTRIES = 100
MAX_DENYLIST_ENTRIES = 200
MAX_DENYLIST_TOKEN_LEN = 4096


def _is_finite_number(value) -> bool:
    """True only for real finite numbers: rejects bool, NaN and +/-Infinity (#44)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def _redacted_root_label(root: str) -> str:
    """Denylist reason for a project root without exposing the local path (#44/M44)."""
    digest = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:12]
    return f"denylist:project_root:#{digest}"

# #102: every metric shown in the report has a formula and tooltip (pt-BR).
GLOSSARY = (
    {"key": "lead_time", "term": "Tempo de entrega (lead time)",
     "formula": "mediana(p50) e p95 de (demand.closed_at − demand.created_at) das demandas concluídas",
     "tooltip": "Tempo entre a abertura da demanda e pronta para merge; produção fica fora do alcance do kit."},
    {"key": "delivery_frequency_per_week", "term": "Frequência de entrega",
     "formula": "demandas concluídas ÷ max(1, semanas entre a primeira abertura e a última conclusão)",
     "tooltip": "Entregas por semana no banco; não é deploy em produção."},
    {"key": "change_failure_rate", "term": "Taxa de falha em mudança",
     "formula": "transições qa→dev e security→dev ÷ cards distintos que alcançaram validation ou done",
     "tooltip": "Retrabalho que volta ao desenvolvimento em relação aos cards entregues/validados."},
    {"key": "failed_recovery_time", "term": "Tempo de recuperação de falha",
     "formula": "mediana(p50) de (próxima transição dev→security/qa/validation/done − transição de retorno para dev)",
     "tooltip": "Quanto tempo um card retornado leva para voltar ao fluxo."},
    {"key": "production_out_of_reach", "term": "Deploys em produção e incidentes",
     "formula": "fora do alcance do kit: o fluxo termina em pronta para merge",
     "tooltip": "Não é zero: requer instrumentação de deploy e incidentes, ausente no banco."},
    {"key": "percentiles", "term": "Percentis de tempo de ciclo",
     "formula": "percentil linear p50/p80/p90/p95 sobre durações de fase (demanda) e ciclo de cards concluídos por responsável (agente)",
     "tooltip": "k=(n−1)·p/100; interpolação linear entre os valores ordenados."},
    {"key": "space", "term": "SPACE adaptado",
     "formula": "satisfação (não instrumentada) · desempenho (FPY, claims verificadas) · atividade (runs, evidências, tokens) · comunicação (mensagens, handoffs, claims) · eficiência (duração de runs, retrabalho, falhas operacionais)",
     "tooltip": "Cobertura das cinco dimensões SPACE com dados do banco; dimensão sem instrumentação aparece como —."},
    {"key": "trend", "term": "Tendência diária e 7 dias",
     "formula": "contagem por dia UTC de demandas concluídas (closed_at) e retornos qa→dev/security→dev; janela móvel de 7 dias comparada aos 7 dias anteriores",
     "tooltip": "Série calculada do banco; exclui is_kit_cycle e denylist."},
    {"key": "autonomy", "term": "Autonomia do operador",
     "formula": "toques = mensagens do operador/intervenções + decisões + transições + card_audits com actor=operator; tempo de resposta = espera humana ÷ decisões do operador",
     "tooltip": "Mede toques e intervenções humanas registrados no banco, sem contar mensagens dos agentes."},
    {"key": "estimate_vs_actual", "term": "Estimativa x realizado",
     "formula": "mediana do ciclo de cards concluídos (done − created_at) agrupada pela complexidade P/M/G (low/medium/high) ÷ meta calibrável targets_s",
     "tooltip": "Usa a complexidade do card como estimativa P/M/G; estimativa explícita de duração não existe no schema."},
    {"key": "scout_vs_diff", "term": "Previsto pelo scout x diff real",
     "formula": "interseção / previsto (recall) e interseção / real (precisão) entre evidências scout_forecast e diff_stat (JSON {files|repos: [...]})",
     "tooltip": "Sem evidências estruturadas no banco, reporta — nomeando a instrumentação ausente."},
    {"key": "lead_tail", "term": "Diagnóstico de cauda de lead time",
     "formula": "p95 de (closed_at − created_at) comparado à faixa configurável; demandas com ciclo ≥ p95 listadas com espera humana, retrabalho e fase mais lenta",
     "tooltip": "Anexo forense gerado por números do banco quando o p95 sai da faixa."},
    {"key": "bands", "term": "Faixas de expectativa",
     "formula": "configuráveis em meta 'metrics.expectation_bands' (warn, bad, direction); veredito bom/atenção/ruim",
     "tooltip": "Limites calibráveis sem alterar schema; padrão embutido no código."},
)


def _meta_get(store: Store, key: str, default):
    row = store.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if row is None:
        return json.loads(json.dumps(default))
    try:
        return json.loads(row[0])
    except (ValueError, TypeError):
        return json.loads(json.dumps(default))


def _meta_set(store: Store, key: str, value) -> None:
    with store.write() as c:
        c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                  (key, json.dumps(value, ensure_ascii=False)))


def get_expectation_bands(store: Store) -> dict:
    """Return the configurable expectation bands (#104), merged over defaults."""
    raw = _meta_get(store, BANDS_META_KEY, {})
    bands = json.loads(json.dumps(DEFAULT_EXPECTATION_BANDS))
    if isinstance(raw, dict):
        for key, val in raw.items():
            if isinstance(val, dict):
                merged = dict(bands.get(key) or {})
                for k in ("warn", "bad"):
                    if _is_finite_number(val.get(k)):
                        merged[k] = float(val[k])
                if val.get("direction") in ("lower_is_better", "higher_is_better"):
                    merged["direction"] = val["direction"]
                bands[key] = merged
    return bands


def set_expectation_bands(store: Store, bands: dict) -> dict:
    """Persist expectation band overrides (warn/bad/direction) in meta; returns effective bands."""
    if not isinstance(bands, dict):
        raise ValueError("bands must be an object")
    if len(bands) > MAX_BAND_ENTRIES:
        raise ValueError(f"bands exceed maximum of {MAX_BAND_ENTRIES} entries")
    clean: dict = {}
    for key, val in bands.items():
        if not isinstance(key, str) or not isinstance(val, dict):
            raise ValueError("each band must be an object keyed by metric id")
        entry: dict = {}
        for k in ("warn", "bad"):
            if k in val:
                if not _is_finite_number(val[k]):
                    raise ValueError(f"{key}.{k} must be a finite number")
                entry[k] = float(val[k])
        if "direction" in val:
            if val["direction"] not in ("lower_is_better", "higher_is_better"):
                raise ValueError(f"{key}.direction invalid")
            entry["direction"] = val["direction"]
        clean[key] = entry
    _meta_set(store, BANDS_META_KEY, clean)
    return get_expectation_bands(store)


def get_estimate_targets(store: Store) -> dict:
    raw = _meta_get(store, ESTIMATE_TARGETS_META_KEY, {})
    targets: dict = {k: float(v) for k, v in DEFAULT_ESTIMATE_TARGETS_S.items()}
    if isinstance(raw, dict):
        for k in targets:
            val = raw.get(k)
            if (isinstance(val, (int, float)) and not isinstance(val, bool)
                    and math.isfinite(val) and val > 0):
                targets[k] = float(val)
    return targets


def set_estimate_targets(store: Store, targets: dict) -> dict:
    if not isinstance(targets, dict):
        raise ValueError("targets must be an object")
    clean: dict = {}
    for k, v in targets.items():
        if k not in DEFAULT_ESTIMATE_TARGETS_S:
            raise ValueError(f"unknown estimate class {k!r}")
        if not _is_finite_number(v) or v <= 0:
            raise ValueError(f"{k} target must be a positive finite number")
        clean[k] = float(v)
    _meta_set(store, ESTIMATE_TARGETS_META_KEY, clean)
    return get_estimate_targets(store)


def get_metrics_denylist(store: Store) -> list:
    raw = _meta_get(store, DENYLIST_META_KEY, [])
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if isinstance(x, str) and x.strip()]


def set_metrics_denylist(store: Store, entries: list) -> list:
    if not isinstance(entries, list) or not all(isinstance(x, str) and x.strip() for x in entries):
        raise ValueError("denylist must be a list of non-empty strings")
    if len(entries) > MAX_DENYLIST_ENTRIES:
        raise ValueError(f"denylist exceeds maximum of {MAX_DENYLIST_ENTRIES} entries")
    if any(len(x.strip()) > MAX_DENYLIST_TOKEN_LEN for x in entries):
        raise ValueError(f"denylist token exceeds maximum length of {MAX_DENYLIST_TOKEN_LEN}")
    clean = sorted({x.strip() for x in entries})
    _meta_set(store, DENYLIST_META_KEY, clean)
    return clean


# #100 estimated cost: LOCAL dated price table in meta. No hardcoded default prices.
PRICE_TABLE_META_KEY = "metrics.price_table"
PRICE_CLASSES = ("input", "output", "cache_read", "cache_write")
PRICE_UNIT = 1_000_000  # prices are per 1M tokens
MAX_PRICE_TABLE_ENTRIES = 32
MAX_PRICE_DATE_LEN = 32
MAX_PRICE_CURRENCY_LEN = 16
# Sanity cap on a price per 1M tokens: rejects absurd values that would overflow cost arithmetic.
MAX_PRICE_VALUE = 1_000_000.0


def _validate_price_table(table) -> dict:
    """Validate a dated price table: ISO date, known token classes, finite positive prices, caps.

    Rejects bool/NaN/Infinity and unknown keys; never fills a default price.
    """
    if not isinstance(table, dict):
        raise ValueError("price table must be an object")
    unknown = sorted(str(k) for k in table.keys() if k not in ("date", "currency", "prices"))
    if unknown:
        raise ValueError("unknown price table keys: " + ", ".join(unknown))
    date = table.get("date")
    if not isinstance(date, str) or not date.strip() or len(date) > MAX_PRICE_DATE_LEN:
        raise ValueError("price table date must be a non-empty ISO date (YYYY-MM-DD)")
    date_s = date.strip()
    # Strict YYYY-MM-DD: reject compact ISO forms such as 20260115.
    if not (len(date_s) == 10 and date_s[4] == "-" and date_s[7] == "-"
            and date_s.isascii() and date_s[:4].isdigit()
            and date_s[5:7].isdigit() and date_s[8:10].isdigit()):
        raise ValueError("price table date must be a valid ISO date (YYYY-MM-DD)")
    try:
        datetime.date.fromisoformat(date_s)
    except ValueError:
        raise ValueError("price table date must be a valid ISO date (YYYY-MM-DD)")
    clean: dict = {"date": date_s}
    if "currency" in table:
        currency = table["currency"]
        if (not isinstance(currency, str) or not currency.strip()
                or len(currency) > MAX_PRICE_CURRENCY_LEN):
            raise ValueError(f"currency must be a non-empty string up to {MAX_PRICE_CURRENCY_LEN} chars")
        clean["currency"] = currency.strip()
    prices = table.get("prices")
    if not isinstance(prices, dict) or not prices:
        raise ValueError("prices must be a non-empty object")
    if len(prices) > MAX_PRICE_TABLE_ENTRIES:
        raise ValueError(f"prices exceed maximum of {MAX_PRICE_TABLE_ENTRIES} entries")
    clean_prices: dict = {}
    for key, val in prices.items():
        if not isinstance(key, str) or key not in PRICE_CLASSES:
            raise ValueError(f"unknown price class {key!r}; allowed: {', '.join(PRICE_CLASSES)}")
        if not _is_finite_number(val) or val <= 0:
            raise ValueError(f"price {key} must be a positive finite number")
        if float(val) > MAX_PRICE_VALUE:
            raise ValueError(f"price {key} exceeds maximum of {MAX_PRICE_VALUE:g} per 1M tokens")
        clean_prices[key] = float(val)
    clean["prices"] = clean_prices
    return clean


def get_price_table(store: Store) -> dict | None:
    """Return the validated local price table from meta, or None when absent/corrupt (#100)."""
    raw = _meta_get(store, PRICE_TABLE_META_KEY, None)
    if raw is None:
        return None
    try:
        return _validate_price_table(raw)
    except ValueError:
        return None


def set_price_table(store: Store, table) -> dict:
    """Persist a validated dated local price table in meta; returns the effective table."""
    clean = _validate_price_table(table)
    _meta_set(store, PRICE_TABLE_META_KEY, clean)
    return clean


def _percentile(values, p: float):
    """Linear-interpolation percentile (numpy-style): k=(n-1)*p/100. None when empty."""
    xs = sorted(float(v) for v in values if v is not None)
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * (float(p) / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    frac = k - lo
    return xs[lo] + (xs[hi] - xs[lo]) * frac


def _percentiles_for(values) -> dict:
    if not values:
        return {"n": 0, "p50": None, "p80": None, "p90": None, "p95": None}
    return {"n": len(values), "p50": _percentile(values, 50), "p80": _percentile(values, 80),
            "p90": _percentile(values, 90), "p95": _percentile(values, 95)}


def _band_status(value, band: dict | None) -> str:
    """good / warn / bad / neutral according to a configurable expectation band."""
    if not _is_finite_number(value) or not band:
        return "neutral"
    direction = band.get("direction", "lower_is_better")
    warn, bad = band.get("warn"), band.get("bad")
    # Bands with missing, bool or non-finite thresholds are invalid: never grade as good.
    if warn is None and bad is None:
        return "neutral"
    if (warn is not None and not _is_finite_number(warn)) or \
            (bad is not None and not _is_finite_number(bad)):
        return "neutral"
    if direction == "higher_is_better":
        if _is_finite_number(bad) and value < bad:
            return "bad"
        if _is_finite_number(warn) and value < warn:
            return "warn"
        return "good"
    if _is_finite_number(bad) and value > bad:
        return "bad"
    if _is_finite_number(warn) and value > warn:
        return "warn"
    return "good"


def _human_wait_s(store: Store, demand_id: str):
    """Human wait: from the document version the operator decided on being saved, to that decision."""
    c = store.conn
    human_wait = None
    for dec in c.execute("SELECT gate, doc_version, created_at FROM decisions WHERE demand_id=? AND by_proxy=0",
                         (demand_id,)).fetchall():
        doc = c.execute("SELECT created_at FROM documents WHERE demand_id=? AND kind=? AND version=?",
                        (demand_id, dec["gate"], dec["doc_version"])).fetchone()
        if doc is not None:
            human_wait = (human_wait or 0.0) + max(0.0, dec["created_at"] - doc[0])
    return human_wait


def _exclusion_info(store: Store, demand_row) -> list:
    """Reasons a demand is excluded from metrics: is_kit_cycle and the configurable denylist (#107)."""
    reasons: list = []
    if demand_row["is_kit_cycle"]:
        reasons.append("is_kit_cycle")
    proj = store.conn.execute("SELECT id, name, root FROM projects WHERE id=?",
                              (demand_row["project_id"],)).fetchone()
    for token in get_metrics_denylist(store):
        reason = _denylist_match(token, demand_row["id"], proj)
        if reason and reason not in reasons:
            reasons.append(reason)
    return reasons


_DENYLIST_PREFIXES = ("demand:", "project_id:", "project:", "project_root:", "root:",
                      "project_name:", "name:")


def _denylist_match(token: str, demand_id: str, proj) -> str | None:
    """Match one denylist token; reason never exposes a raw local path (#44/M44, #46).

    Explicit prefixes: demand:, project:/project_id:, root:/project_root:, name:/project_name:.
    Bare tokens match demand id, project id and project root only — a bare project name never
    matches (project name requires the explicit name:/project_name: prefix).
    """
    prefix, value = None, token
    for p in _DENYLIST_PREFIXES:
        if token.startswith(p):
            prefix, value = p, token[len(p):].strip()
            break
    if prefix == "demand:":
        return f"denylist:demand:{value}" if value == demand_id else None
    if prefix in ("project:", "project_id:"):
        return f"denylist:project_id:{value}" if proj is not None and value == proj["id"] else None
    if prefix in ("root:", "project_root:"):
        if proj is not None and value == proj["root"]:
            return _redacted_root_label(value)
        return None
    if prefix in ("name:", "project_name:"):
        if proj is not None and value == proj["name"]:
            return f"denylist:project_name:{value}"
        return None
    # unprefixed token: ids and root only (never bare project name)
    if token == demand_id:
        return f"denylist:demand:{token}"
    if proj is not None:
        if token == proj["id"]:
            return f"denylist:project_id:{token}"
        if token == proj["root"]:
            return _redacted_root_label(token)
    return None


def _scope_demands(store: Store, project_id: str):
    """Non-excluded demands of a project (is_kit_cycle and denylist filtered out)."""
    rows = store.conn.execute(
        "SELECT id, title, project_id, created_at, closed_at, status, phase, is_kit_cycle "
        "FROM demands WHERE project_id=? ORDER BY created_at, id", (project_id,)).fetchall()
    return [r for r in rows if not _exclusion_info(store, r)]


def _evidence_json_rows(store: Store, demand_id: str, kind: str) -> list:
    out = []
    for r in store.conn.execute("SELECT data FROM evidence WHERE demand_id=? AND kind=? ORDER BY created_at, id",
                                (demand_id, kind)).fetchall():
        try:
            raw = zlib.decompress(r["data"]).decode("utf-8")
            out.append(json.loads(raw))
        except (ValueError, TypeError, UnicodeDecodeError, zlib.error):  # FINDING-L13
            continue
    return out


def _extract_predicted_set(items: list) -> set:
    tokens: set = set()
    for obj in items:
        if isinstance(obj, list):
            vals = obj
        elif isinstance(obj, dict):
            vals = obj.get("repos") if isinstance(obj.get("repos"), list) else obj.get("files")
        else:
            vals = None
        if isinstance(vals, list):
            tokens.update(str(v).strip() for v in vals if isinstance(v, str) and v.strip())
    return tokens


def _empty_metrics(reasons: list, bands: dict) -> dict:
    missing = "demanda excluída das métricas: " + ", ".join(reasons)
    def _e(eid, label, unit="s"):
        return {"id": eid, "label": label, "value": None, "unit": unit, "status": "missing",
                "missing": missing, "band": bands.get(eid), "band_status": "neutral"}
    return {
        "excluded": True,
        "excluded_reasons": reasons,
        "bands": bands,
        "dora": [
            _e("lead_time_p50_s", "Tempo de entrega (lead time p50)"),
            _e("delivery_frequency_per_week", "Frequência de entrega (por semana)", "entregas/semana"),
            _e("change_failure_rate", "Taxa de falha em mudança", "razão"),
            _e("failed_recovery_time_p50_s", "Tempo de recuperação de falha (p50)"),
            {"id": "production_deploys_incidents", "label": "Deploys em produção e incidentes",
             "value": None, "unit": "", "status": "missing", "missing": missing,
             "band": None, "band_status": "neutral"},
        ],
        "space": [
            {"id": "satisfaction", "label": "Satisfação e bem-estar", "value": None, "status": "missing",
             "missing": missing, "details": {}},
            {"id": "performance", "label": "Desempenho", "value": None, "status": "missing",
             "missing": missing, "details": {}},
            {"id": "activity", "label": "Atividade", "value": None, "status": "missing",
             "missing": missing, "details": {}},
            {"id": "communication", "label": "Comunicação e colaboração", "value": None, "status": "missing",
             "missing": missing, "details": {}},
            {"id": "efficiency", "label": "Eficiência e fluxo", "value": None, "status": "missing",
             "missing": missing, "details": {}},
        ],
        "percentiles": {"phase": {}, "agent": {}},
        "trend": {"daily": [], "last_7d": None, "previous_7d": None, "missing": missing},
        "autonomy": {"operator_messages": None, "operator_interventions": None, "operator_decisions": None,
                     "operator_transitions": None, "operator_card_actions": None, "total_touches": None,
                     "avg_response_s": None, "touches_per_done_card": None, "missing": missing},
        "glossary": list(GLOSSARY),
        "estimate_vs_actual": {"classes": {}, "targets_s": {}, "missing": missing},
        "scout_vs_diff": {"available": False, "predicted": [], "actual": [], "matched": [],
                          "missing_in_actual": [], "unexpected": [], "precision": None, "recall": None,
                          "missing": missing},
        "lead_tail": {"p95_s": None, "band": None, "band_status": "neutral", "out_of_band": False,
                      "drivers": [], "narrative": [], "missing": missing},
    }


def _card_bounce_recovery(store: Store, demand_ids: list) -> tuple:
    """Count card bounces (qa/security→dev) and compute recovery durations in seconds."""
    if not demand_ids:
        return 0, []
    placeholders = ",".join("?" * len(demand_ids))
    rows = store.conn.execute(
        f"SELECT card_id, from_state, to_state, created_at FROM transitions "
        f"WHERE demand_id IN ({placeholders}) AND card_id IS NOT NULL ORDER BY card_id, id",
        demand_ids).fetchall()
    by_card: dict = defaultdict(list)
    for r in rows:
        by_card[r["card_id"]].append(r)
    bounces = 0
    recoveries: list = []
    for trs in by_card.values():
        for i, r in enumerate(trs):
            if r["to_state"] != "dev" or r["from_state"] not in ("qa", "security"):
                continue
            bounces += 1
            for nxt in trs[i + 1:]:
                if nxt["from_state"] == "dev" and nxt["to_state"] in ("security", "qa", "validation", "done"):
                    recoveries.append(max(0.0, nxt["created_at"] - r["created_at"]))
                    break
    return bounces, recoveries


def compute_metrics(store: Store, demand_id: str) -> dict:
    """Compute adapted DORA/SPACE/percentiles/trend/autonomy/estimate/scout/lead-tail from the DB.

    Zero model estimation: every number comes from SQLite; missing instrumentation renders as '—'.
    """
    c = store.conn
    bands = get_expectation_bands(store)
    d = c.execute("SELECT * FROM demands WHERE id=?", (demand_id,)).fetchone()
    if d is None:
        return _empty_metrics(["demanda inexistente"], bands)
    reasons = _exclusion_info(store, d)
    if reasons:
        return _empty_metrics(reasons, bands)

    project_id = d["project_id"]
    scope = _scope_demands(store, project_id)
    scope_ids = [r["id"] for r in scope]
    placeholders = ",".join("?" * len(scope_ids)) if scope_ids else "''"

    # ---- #94 percentiles: phase durations and per-agent completed card cycle time (project scope) ----
    phase_vals: dict = defaultdict(list)
    for dem in scope:
        rows = c.execute("SELECT from_state, to_state, created_at FROM transitions "
                         "WHERE demand_id=? AND card_id IS NULL ORDER BY id", (dem["id"],)).fetchall()
        for a, b in zip(rows, rows[1:]):
            phase_vals[a["to_state"]].append(max(0.0, b["created_at"] - a["created_at"]))
    phase_pct = {phase: _percentiles_for(vals) for phase, vals in sorted(phase_vals.items()) if vals}

    agent_vals: dict = defaultdict(list)
    if scope_ids:
        cards = c.execute(
            f"SELECT id, assignee, created_at FROM cards WHERE demand_id IN ({placeholders}) "
            f"AND level!='epic' AND assignee IS NOT NULL", scope_ids).fetchall()
        done_rows = c.execute(
            f"SELECT card_id, min(created_at) done_at FROM transitions WHERE demand_id IN ({placeholders}) "
            f"AND card_id IS NOT NULL AND to_state='done' GROUP BY card_id", scope_ids).fetchall()
        done_at = {r["card_id"]: r["done_at"] for r in done_rows}
        for card in cards:
            if card["id"] in done_at and done_at[card["id"]] is not None:
                agent_vals[card["assignee"]].append(max(0.0, done_at[card["id"]] - card["created_at"]))
    agent_pct = {ag: _percentiles_for(vals) for ag, vals in sorted(agent_vals.items()) if vals}

    # ---- #91 DORA adapted (5 metrics, production marked out of reach, never zero) ----
    closed = [r for r in scope if r["closed_at"] is not None]
    lead_times = [max(0.0, r["closed_at"] - r["created_at"]) for r in closed]
    lead_p50 = _percentile(lead_times, 50)
    lead_p95 = _percentile(lead_times, 95)
    if lead_times:
        span = max(r["closed_at"] for r in closed) - min(r["created_at"] for r in scope)
        weeks = max(1.0, span / (7 * 86400.0))
        delivery_freq = len(closed) / weeks
        delivery_missing = None
    else:
        delivery_freq = None
        delivery_missing = "sem demandas concluídas (pronta para merge) com closed_at registrado"

    bounces, recoveries = _card_bounce_recovery(store, scope_ids)
    if scope_ids:
        denom = c.execute(
            f"SELECT count(DISTINCT card_id) FROM transitions WHERE demand_id IN ({placeholders}) "
            f"AND card_id IS NOT NULL AND to_state IN ('validation','done')", scope_ids).fetchone()[0]
    else:
        denom = 0
    cfr = (bounces / denom) if denom else None
    cfr_missing = None if denom else "nenhum card alcançou validação ou concluído no banco"
    rec_p50 = _percentile(recoveries, 50)
    if rec_p50 is not None:
        rec_missing = None
    elif bounces:
        rec_missing = "retornos para dev sem transição posterior de reentrada registrada"
    else:
        rec_missing = "sem retornos de QA/segurança para dev registrados"

    def dora_entry(eid, label, value, unit, missing, is_out_of_reach=False):
        status = "out_of_reach" if is_out_of_reach else ("ok" if value is not None else "missing")
        return {"id": eid, "label": label, "value": value, "unit": unit, "status": status,
                "missing": missing if value is None else None, "band": bands.get(eid),
                "band_status": _band_status(value, bands.get(eid))}
    dora = [
        dora_entry("lead_time_p50_s", "Tempo de entrega (lead time p50)", lead_p50, "s",
                   None if lead_p50 is not None else "sem demandas concluídas (pronta para merge) com created_at/closed_at"),
        dora_entry("delivery_frequency_per_week", "Frequência de entrega (por semana)", delivery_freq,
                   "entregas/semana", delivery_missing),
        dora_entry("change_failure_rate", "Taxa de falha em mudança", cfr, "razão", cfr_missing),
        dora_entry("failed_recovery_time_p50_s", "Tempo de recuperação de falha (p50)", rec_p50, "s", rec_missing),
        dora_entry("production_deploys_incidents", "Deploys em produção e incidentes", None, "",
                   "produção fora do alcance do kit (o fluxo termina em pronta para merge); "
                   "requer instrumentação de deploy e incidentes", is_out_of_reach=True),
    ]

    # ---- #93 SPACE adapted ----
    fpy_scope = None
    if scope_ids:
        reached_ids = {r[0] for r in c.execute(
            f"SELECT DISTINCT card_id FROM transitions WHERE demand_id IN ({placeholders}) "
            f"AND card_id IS NOT NULL AND to_state='validation'", scope_ids).fetchall()}
        bounced_ids = {r[0] for r in c.execute(
            f"SELECT DISTINCT card_id FROM transitions WHERE demand_id IN ({placeholders}) "
            f"AND card_id IS NOT NULL AND from_state='qa' AND to_state='dev'", scope_ids).fetchall()}
        fpy_scope = (len(reached_ids - bounced_ids) / len(reached_ids)) if reached_ids else None
    claim_counts = {}
    if scope_ids:
        for r in c.execute(f"SELECT coalesce(verdict,'unchecked') v, count(*) n FROM claims "
                           f"WHERE demand_id IN ({placeholders}) GROUP BY v", scope_ids).fetchall():
            claim_counts[r["v"]] = r["n"]
    checked_claims = sum(v for k, v in claim_counts.items() if k != "unchecked")
    verified_rate = (claim_counts.get("verified", 0) / checked_claims) if checked_claims else None
    done_cards = c.execute(
        f"SELECT count(*) FROM cards WHERE demand_id IN ({placeholders}) AND level!='epic' "
        f"AND column_name='done'", scope_ids).fetchone()[0] if scope_ids else 0
    perf_details = {"fpy": fpy_scope, "verified_claim_rate": verified_rate, "done_cards": done_cards,
                    "verified_claims": claim_counts.get("verified", 0)}
    perf_available = fpy_scope is not None or verified_rate is not None or done_cards > 0

    runs_row = c.execute(
        f"SELECT count(*) n, coalesce(sum(input_tokens),0)+coalesce(sum(output_tokens),0) tokens, "
        f"sum(CASE WHEN status='operational_failure' THEN 1 ELSE 0 END) op_fail, "
        f"count(duration_ms) dur_n, avg(duration_ms) dur_avg FROM runs "
        f"WHERE demand_id IN ({placeholders})", scope_ids).fetchone() if scope_ids else None
    ev_count = c.execute(
        f"SELECT count(*) FROM evidence WHERE demand_id IN ({placeholders})", scope_ids).fetchone()[0] if scope_ids else 0
    tr_count = c.execute(
        f"SELECT count(*) FROM transitions WHERE demand_id IN ({placeholders}) AND card_id IS NOT NULL",
        scope_ids).fetchone()[0] if scope_ids else 0
    runs_n = runs_row["n"] if runs_row else 0
    tokens_total = runs_row["tokens"] if runs_row else 0
    activity_available = runs_n > 0 or ev_count > 0 or tr_count > 0
    activity_details = {"runs": runs_n, "evidence": ev_count, "card_transitions": tr_count,
                        "tokens_input_output": tokens_total}

    msg_n = c.execute(
        f"SELECT count(*) FROM messages WHERE demand_id IN ({placeholders}) AND author!='operator' "
        f"AND kind IN ('message','consult','handoff')", scope_ids).fetchone()[0] if scope_ids else 0
    handoff_n = c.execute(
        f"SELECT count(*) FROM messages WHERE demand_id IN ({placeholders}) AND kind='handoff'",
        scope_ids).fetchone()[0] if scope_ids else 0
    claims_n = c.execute(
        f"SELECT count(*) FROM claims WHERE demand_id IN ({placeholders})", scope_ids).fetchone()[0] if scope_ids else 0
    comm_available = msg_n > 0 or handoff_n > 0 or claims_n > 0
    comm_details = {"messages": msg_n, "handoffs": handoff_n, "claims": claims_n}

    run_durations = []
    if scope_ids:
        run_durations = [r[0] / 1000.0 for r in c.execute(
            f"SELECT duration_ms FROM runs WHERE demand_id IN ({placeholders}) "
            f"AND duration_ms IS NOT NULL", scope_ids).fetchall()]
    rework_total = bounces
    rework_per_done = (rework_total / done_cards) if done_cards else None
    op_fail_n = runs_row["op_fail"] if runs_row and runs_row["op_fail"] is not None else None
    op_fail_rate = (op_fail_n / runs_n) if (runs_n and op_fail_n is not None) else None
    efficiency_details = {"median_run_duration_s": _percentile(run_durations, 50),
                          "rework_per_done_card": rework_per_done,
                          "operational_failure_rate": op_fail_rate,
                          "rework_events": rework_total}
    eff_available = bool(run_durations) or rework_per_done is not None or op_fail_rate is not None

    def space_entry(eid, label, details, available, missing):
        return {"id": eid, "label": label, "value": details if available else None,
                "status": "ok" if available else "missing", "missing": None if available else missing,
                "details": details}
    space = [
        space_entry("satisfaction", "Satisfação e bem-estar", {}, False,
                    "bem-estar/satisfação não instrumentado no banco (sem pesquisa ou feedback de agentes)"),
        space_entry("performance", "Desempenho", perf_details, perf_available,
                    "sem FPY, claims verificadas ou cards concluídos registrados"),
        space_entry("activity", "Atividade", activity_details, activity_available,
                    "sem execuções (runs), evidências ou transições de cards registradas"),
        space_entry("communication", "Comunicação e colaboração", comm_details, comm_available,
                    "sem mensagens, handoffs ou claims registrados"),
        space_entry("efficiency", "Eficiência e fluxo", efficiency_details, eff_available,
                    "sem duração de execução (runs.duration_ms), retrabalho ou cards concluídos"),
    ]

    # ---- #99 daily / 7d trend (calendar days UTC) ----
    now_ts = time.time()
    today = datetime.datetime.fromtimestamp(now_ts, datetime.timezone.utc).date()
    day_starts = [datetime.datetime.combine(today - datetime.timedelta(days=i),
                                            datetime.time.min, tzinfo=datetime.timezone.utc).timestamp()
                  for i in range(6, -1, -1)]
    trend_missing = None if scope_ids else "sem demandas no projeto para a série temporal"
    daily = []
    for idx, start in enumerate(day_starts):
        end = day_starts[idx + 1] if idx + 1 < len(day_starts) else start + 86400
        deliveries = sum(1 for r in closed if r["closed_at"] is not None and start <= r["closed_at"] < end)
        rework_day = 0
        if scope_ids:
            rework_day = c.execute(
                f"SELECT count(*) FROM transitions WHERE demand_id IN ({placeholders}) AND card_id IS NOT NULL "
                f"AND ((from_state='qa' AND to_state='dev') OR (from_state='security' AND to_state='dev')) "
                f"AND created_at>=? AND created_at<?", [*scope_ids, start, end]).fetchone()[0]
        daily.append({"date": datetime.datetime.fromtimestamp(start, datetime.timezone.utc).date().isoformat(),
                      "deliveries": deliveries, "rework": rework_day})
    window_start = day_starts[0]
    prev_start = window_start - 7 * 86400
    def _window_summary(start, end):
        deliveries = sum(1 for r in closed if r["closed_at"] is not None and start <= r["closed_at"] < end)
        if scope_ids:
            rework_cnt = c.execute(
                f"SELECT count(*) FROM transitions WHERE demand_id IN ({placeholders}) AND card_id IS NOT NULL "
                f"AND ((from_state='qa' AND to_state='dev') OR (from_state='security' AND to_state='dev')) "
                f"AND created_at>=? AND created_at<?", [*scope_ids, start, end]).fetchone()[0]
        else:
            rework_cnt = 0
        cycles = [max(0.0, r["closed_at"] - r["created_at"]) for r in closed
                  if r["closed_at"] is not None and start <= r["closed_at"] < end]
        return {"deliveries": deliveries, "rework": rework_cnt,
                "median_cycle_s": _percentile(cycles, 50), "n_closed": len(cycles)}
    trend = {
        "daily": daily,
        "last_7d": None if trend_missing else _window_summary(window_start, now_ts + 1),
        "previous_7d": None if trend_missing else _window_summary(prev_start, window_start),
        "missing": trend_missing,
    }

    # ---- #101 autonomy: operator touches/interventions ----
    op_msgs = c.execute(
        "SELECT count(*) FROM messages WHERE demand_id=? AND (author='operator' OR kind='operator')",
        (demand_id,)).fetchone()[0]
    op_interventions = c.execute(
        "SELECT count(*) FROM messages WHERE demand_id=? AND (author='operator' OR kind='intervention')",
        (demand_id,)).fetchone()[0]
    op_decisions = c.execute(
        "SELECT count(*) FROM decisions WHERE demand_id=? AND actor='operator'", (demand_id,)).fetchone()[0]
    op_transitions = c.execute(
        "SELECT count(*) FROM transitions WHERE demand_id=? AND actor='operator'", (demand_id,)).fetchone()[0]
    op_audits = c.execute(
        "SELECT count(*) FROM card_audits WHERE demand_id=? AND actor='operator'", (demand_id,)).fetchone()[0]
    total_touches = op_msgs + op_decisions + op_transitions + op_audits
    human_wait = _human_wait_s(store, demand_id)
    avg_response = (human_wait / op_decisions) if (op_decisions and human_wait is not None) else None
    done_here = c.execute(
        "SELECT count(*) FROM cards WHERE demand_id=? AND level!='epic' AND column_name='done'",
        (demand_id,)).fetchone()[0]
    touches_per_done = (total_touches / done_here) if done_here else None
    autonomy = {
        "operator_messages": op_msgs,
        "operator_interventions": op_interventions,
        "operator_decisions": op_decisions,
        "operator_transitions": op_transitions,
        "operator_card_actions": op_audits,
        "total_touches": total_touches,
        "avg_response_s": avg_response,
        "avg_response_missing": None if avg_response is not None else
        "sem decisões do operador com documento versionado para medir tempo de resposta",
        "touches_per_done_card": touches_per_done,
        "touches_per_done_missing": None if touches_per_done is not None else "sem cards concluídos",
        "band": bands.get("touches_per_done_card"),
        "band_status": _band_status(touches_per_done, bands.get("touches_per_done_card")),
    }

    # ---- #97 estimate (complexity P/M/G) vs actual ----
    targets = get_estimate_targets(store)
    est_classes: dict = {}
    cards_here = c.execute(
        "SELECT id, complexity, created_at FROM cards WHERE demand_id=? AND level='task' "
        "AND complexity IS NOT NULL", (demand_id,)).fetchall()
    for card in cards_here:
        row = c.execute("SELECT min(created_at) FROM transitions WHERE demand_id=? AND card_id=? AND to_state='done'",
                        (demand_id, card["id"])).fetchone()
        if row is None or row[0] is None:
            continue
        actual = max(0.0, row[0] - card["created_at"])
        cls = card["complexity"]
        if cls not in est_classes:
            est_classes[cls] = {"actual": []}
        est_classes[cls]["actual"].append(actual)
    estimate_out: dict = {}
    for cls, data in sorted(est_classes.items()):
        vals = data["actual"]
        median = _percentile(vals, 50)
        target = targets.get(cls)
        ratio = (median / target) if (median is not None and target) else None
        if ratio is None:
            verdict = "neutral"
        elif ratio <= 1.0:
            verdict = "good"
        elif ratio <= 2.0:
            verdict = "warn"
        else:
            verdict = "bad"
        estimate_out[cls] = {"n": len(vals), "median_actual_s": median, "target_s": target,
                             "ratio": ratio, "delta_s": (median - target) if (median is not None and target) else None,
                             "verdict": verdict}
    estimate_missing = None if estimate_out else (
        "sem cards concluídos com complexidade (estimativa P/M/G) e transição para done; "
        "estimativa explícita de duração não existe no schema")
    estimate_vs_actual = {"classes": estimate_out, "targets_s": targets, "missing": estimate_missing}

    # ---- #98 scout forecast vs real diff (structured evidence in the DB) ----
    predicted = _extract_predicted_set(_evidence_json_rows(store, demand_id, "scout_forecast"))
    actual = _extract_predicted_set(_evidence_json_rows(store, demand_id, "diff_stat"))
    if predicted and actual:
        matched = sorted(predicted & actual)
        missing_actual = sorted(predicted - actual)
        unexpected = sorted(actual - predicted)
        scout_missing = None
        available = True
    else:
        matched, missing_actual, unexpected = [], [], []
        parts = []
        if not predicted:
            parts.append("scout_forecast (previsto pelo scout)")
        if not actual:
            parts.append("diff_stat (diff real)")
        scout_missing = "instrumentação ausente no banco: sem evidência " + " e ".join(parts)
        available = False
    scout_vs_diff = {
        "available": available,
        "predicted": sorted(predicted),
        "actual": sorted(actual),
        "matched": matched,
        "missing_in_actual": missing_actual,
        "unexpected": unexpected,
        "precision": (len(matched) / len(actual)) if (available and actual) else None,
        "recall": (len(matched) / len(predicted)) if (available and predicted) else None,
        "missing": scout_missing,
    }

    # ---- #112 lead tail diagnosis (forensic annex for p95 outside band) ----
    lead_band = bands.get("lead_time_p95_s")
    lead_status = _band_status(lead_p95, lead_band)
    out_of_band = lead_status in ("warn", "bad")
    drivers = []
    narrative = []
    lead_missing = None if lead_times else "sem demandas concluídas com closed_at para calcular p95"
    if lead_times:
        for dem in closed:
            cycle = max(0.0, dem["closed_at"] - dem["created_at"])
            if lead_p95 is not None and cycle >= lead_p95:
                hw = _human_wait_s(store, dem["id"])
                rew = c.execute(
                    "SELECT count(*) FROM transitions WHERE demand_id=? AND card_id IS NOT NULL AND "
                    "((from_state='qa' AND to_state='dev') OR (from_state='security' AND to_state='dev'))",
                    (dem["id"],)).fetchone()[0]
                phase_rows = c.execute(
                    "SELECT to_state, created_at FROM transitions WHERE demand_id=? AND card_id IS NULL ORDER BY id",
                    (dem["id"],)).fetchall()
                slowest_phase, slowest_s = None, None
                for a, b in zip(phase_rows, phase_rows[1:]):
                    dur = max(0.0, b["created_at"] - a["created_at"])
                    if slowest_s is None or dur > slowest_s:
                        slowest_phase, slowest_s = a["to_state"], dur
                drivers.append({"demand_id": dem["id"], "title": dem["title"], "cycle_s": cycle,
                                "human_wait_s": hw, "rework": rew, "slowest_phase": slowest_phase,
                                "slowest_phase_s": slowest_s})
        drivers.sort(key=lambda x: x["cycle_s"], reverse=True)
        drivers = drivers[:5]
        narrative.append(
            f"p95 de lead time = {_fmt(lead_p95)} s (faixa configurada: atenção até "
            f"{_fmt(lead_band.get('warn') if lead_band else None)} s, ruim acima de "
            f"{_fmt(lead_band.get('bad') if lead_band else None)} s); veredito: {lead_status}.")
        if out_of_band:
            narrative.append("p95 fora da faixa: anexo forense das demandas no topo da cauda.")
        else:
            narrative.append("p95 dentro da faixa configurada.")
        for drv in drivers:
            narrative.append(
                f"Demanda {drv['demand_id']} ({drv['title'] or DASH}): ciclo {_fmt(drv['cycle_s'])} s; "
                f"espera humana {_fmt(drv['human_wait_s'])} s; retrabalho {drv['rework']}; "
                f"fase mais lenta {PHASE_LABELS.get(drv['slowest_phase'], drv['slowest_phase'] or DASH)} "
                f"({_fmt(drv['slowest_phase_s'])} s).")
    else:
        narrative.append("Sem demandas concluídas registradas; instrumentação ausente: closed_at em demands.")
    lead_tail = {"p95_s": lead_p95, "band": lead_band, "band_status": lead_status,
                 "out_of_band": out_of_band, "drivers": drivers,
                 "narrative": narrative, "missing": lead_missing}

    return {
        "excluded": False,
        "excluded_reasons": [],
        "bands": bands,
        "dora": dora,
        "space": space,
        "percentiles": {"phase": phase_pct, "agent": agent_pct},
        "trend": trend,
        "autonomy": autonomy,
        "glossary": list(GLOSSARY),
        "estimate_vs_actual": estimate_vs_actual,
        "scout_vs_diff": scout_vs_diff,
        "lead_tail": lead_tail,
    }


FLOW_STAGE_LABELS = (
    ("dependency_wait_s", "Espera por dependência (card_deps)"),
    ("queue_wait_s", "Espera em fila (dispatcher_items)"),
    ("execution_s", "Execução"),
    ("human_wait_s", "Espera humana"),
)


def _card_execution_start(c, demand_id: str, card_id: str):
    """First time the card entered execution (dev column); falls back to its first transition."""
    row = c.execute(
        "SELECT min(created_at) FROM transitions WHERE demand_id=? AND card_id=? AND to_state='dev'",
        (demand_id, card_id)).fetchone()
    if row is not None and row[0] is not None:
        return row[0]
    row = c.execute(
        "SELECT min(created_at) FROM transitions WHERE demand_id=? AND card_id=?",
        (demand_id, card_id)).fetchone()
    return row[0] if row is not None else None


MISSING_MAX_ITEMS = 10


def _capped_join(items, sep: str = "; ", limit: int = MISSING_MAX_ITEMS) -> str:
    """FINDING-METRICS-B-LOW: a 'missing' text lists at most ``limit`` items, then says how many were left out."""
    items = list(items)
    text = sep.join(items[:limit])
    if len(items) > limit:
        text += f"{sep}… e mais {len(items) - limit}"
    return text


def compute_flow_funnel(store: Store, demand_id: str) -> dict:
    """Flow funnel (#92) per card and per demand from DB rows only.

    Stages: dependency wait (card_deps -> done transition of the dependency), queue wait
    (dispatcher_items queued/claimed/done with claimed_at or updated_at), execution (first dev
    transition -> done transition) and human wait (documents -> operator decisions, demand-level
    only: decisions/documents have no card_id). Missing rows render '—' naming the missing data.
    """
    c = store.conn
    demand = c.execute("SELECT id, created_at, closed_at FROM demands WHERE id=?", (demand_id,)).fetchone()
    cards_rows = c.execute(
        "SELECT id, title, assignee, column_name, created_at FROM cards "
        "WHERE demand_id=? AND level!='epic' ORDER BY created_at, id", (demand_id,)).fetchall()

    def _done_at(card_id: str):
        row = c.execute(
            "SELECT min(created_at) FROM transitions WHERE demand_id=? AND card_id=? AND to_state='done'",
            (demand_id, card_id)).fetchone()
        return row[0] if row is not None else None

    cards: dict = {}

    for card in cards_rows:
        cid = card["id"]
        done_at = _done_at(cid)
        missing: dict = {}
        row_missing: dict = {}

        # dependency wait: card_deps -> done transition of every dependency
        deps = [r["depends_on"] for r in c.execute(
            "SELECT depends_on FROM card_deps WHERE card_id=? ORDER BY depends_on", (cid,)).fetchall()]
        if deps:
            dep_done = {d: _done_at(d) for d in deps}
            pending = sorted(d for d, ts in dep_done.items() if ts is None)
            if pending:
                dep_wait = None
                row_missing["dependency_wait_s"] = (
                    "dependência sem transição para done em transitions: " + ", ".join(pending))
            else:
                dep_wait = max(0.0, max(ts for ts in dep_done.values() if ts is not None) - card["created_at"])
        else:
            dep_wait = None
            row_missing["dependency_wait_s"] = "card sem dependências registradas em card_deps"

        # queue wait: dispatcher_items rows of the card (queued/claimed stage)
        items = c.execute(
            "SELECT status, created_at, updated_at, claimed_at FROM dispatcher_items "
            "WHERE demand_id=? AND card_id=? ORDER BY created_at, rowid", (demand_id, cid)).fetchall()
        if not items:
            queue_wait = None
            row_missing["queue_wait_s"] = (
                "sem registros em dispatcher_items (fila não instrumentada para o card)")
        else:
            waits: list = []
            unmeasured: list = []
            for it in items:
                if it["claimed_at"] is not None:
                    waits.append(max(0.0, it["claimed_at"] - it["created_at"]))
                elif it["status"] in ("queued", "claimed") and it["updated_at"] is not None:
                    waits.append(max(0.0, it["updated_at"] - it["created_at"]))
                else:
                    unmeasured.append(str(it["status"]))
            if waits:
                queue_wait = sum(waits)
            else:
                queue_wait = None
                row_missing["queue_wait_s"] = (
                    "dispatcher_items sem claimed_at/updated_at para medir fila (status: "
                    + ", ".join(sorted(set(unmeasured))) + ")")

        # execution: first dev transition -> done transition
        start_at = _card_execution_start(c, demand_id, cid)
        if done_at is None or start_at is None:
            execution = None
            if done_at is None:
                row_missing["execution_s"] = (
                    "card sem transição para done em transitions (execução não concluída)")
            else:
                row_missing["execution_s"] = (
                    "card sem transições de coluna em transitions (início de execução ausente)")
        else:
            execution = max(0.0, done_at - start_at)

        # human wait has no card_id in the schema: measured at demand level only
        row_missing["human_wait_s"] = "decisões/documentos sem card_id (espera humana só por demanda)"
        cards[cid] = {
            "card_id": cid, "title": card["title"], "assignee": card["assignee"],
            "column": card["column_name"], "created_at": card["created_at"], "done_at": done_at,
            "dependency_wait_s": dep_wait, "queue_wait_s": queue_wait,
            "execution_s": execution, "human_wait_s": None,
            "missing": dict(missing, **row_missing),
        }

    human_wait = _human_wait_s(store, demand_id)
    human_missing = None if human_wait is not None else (
        "sem decisões do operador com documento versionado em documents/decisions "
        "para medir espera humana")
    cycle = None
    cycle_missing = "demanda sem closed_at em demands (ciclo não concluído)"
    if demand is not None and demand["closed_at"] is not None:
        cycle = max(0.0, demand["closed_at"] - demand["created_at"])
        cycle_missing = None

    def _demand_stage(field: str, missing_key: str) -> dict:
        """Demand aggregate only when every non-epic card has a measured value for the stage.

        Any unmeasured card (pending dependency, unmeasured queue, planned execution) makes the
        demand stage None and 'missing' names each unmeasured card and its source.
        """
        measured = [c[field] for c in cards.values() if c[field] is not None]
        unmeasured = [(cid, c["missing"].get(missing_key) or "sem medição")
                      for cid, c in cards.items() if c[field] is None]
        if unmeasured:
            detail = _capped_join(f"{cid}: {reason}" for cid, reason in unmeasured)
            return {"value": None, "cards": len(measured),
                    "missing": "demanda parcial (agregado não somado): " + detail}
        return {"value": sum(measured), "cards": len(measured), "missing": None}

    if cards_rows:
        dep_stage = _demand_stage("dependency_wait_s", "dependency_wait_s")
        queue_stage = _demand_stage("queue_wait_s", "queue_wait_s")
        exec_stage = _demand_stage("execution_s", "execution_s")
    else:
        no_cards = "sem cards (task/subtask) na demanda para medir o funil"
        dep_stage = {"value": None, "cards": 0, "missing": no_cards}
        queue_stage = {"value": None, "cards": 0, "missing": no_cards}
        exec_stage = {"value": None, "cards": 0, "missing": no_cards}

    return {
        "cards": cards,
        "demand": {
            "cycle_s": cycle,
            "cycle_missing": cycle_missing,
            "human_wait_s": human_wait,
            "stages": {
                "dependency_wait_s": dep_stage,
                "queue_wait_s": queue_stage,
                "execution_s": exec_stage,
                "human_wait_s": {"value": human_wait, "cards": 0, "missing": human_missing},
            },
        },
    }


def _token_totals(i, o, cr, cw) -> dict:
    return {"input": int(i or 0), "output": int(o or 0),
            "cache_read": int(cr or 0), "cache_write": int(cw or 0)}


def _tokens_total(tokens: dict) -> int:
    return sum(int(tokens.get(k) or 0) for k in PRICE_CLASSES)


def _estimate_cost(tokens: dict, table: dict | None) -> tuple:
    """(cost, missing reason): tokens x price from the local table; no table => (None, reason)."""
    if table is None:
        return None, "tabela de preços ausente em meta (metrics.price_table); nenhum preço default é usado"
    prices = table.get("prices") or {}
    used = [cls for cls in PRICE_CLASSES if int(tokens.get(cls) or 0) > 0]
    lacking = [cls for cls in used if cls not in prices]
    if lacking:
        return None, "classe(s) de token sem preço na tabela local: " + ", ".join(lacking)
    try:
        cost = sum(float(tokens.get(cls) or 0) * float(prices[cls]) / PRICE_UNIT
                   for cls in PRICE_CLASSES if cls in prices)
    except (OverflowError, ValueError):
        return None, "custo estimado excede limite numérico (overflow); tabela de preços suspeita"
    if not _is_finite_number(cost):
        return None, "custo estimado excede limite numérico (overflow); tabela de preços suspeita"
    return cost, None


def compute_estimated_cost(store: Store, demand_id: str) -> dict:
    """Estimated cost (#100) per card and per member: tokens x LOCAL dated price table in meta.

    Always labelled 'estimado' with the table date; no hardcoded default prices (no table =>
    None and '—' naming the missing price table). Tokens come from the runs table.
    """
    c = store.conn
    table = get_price_table(store)
    table_missing = None if table is not None else (
        "tabela de preços ausente em meta (metrics.price_table); nenhum preço default é usado")
    member_rows = c.execute(
        "SELECT agent, coalesce(sum(input_tokens),0) i, coalesce(sum(output_tokens),0) o, "
        "coalesce(sum(cache_read),0) cr, coalesce(sum(cache_write),0) cw, count(*) n "
        "FROM runs WHERE demand_id=? GROUP BY agent ORDER BY agent", (demand_id,)).fetchall()
    card_rows = c.execute(
        "SELECT card_id, coalesce(sum(input_tokens),0) i, coalesce(sum(output_tokens),0) o, "
        "coalesce(sum(cache_read),0) cr, coalesce(sum(cache_write),0) cw, count(*) n "
        "FROM runs WHERE demand_id=? AND card_id IS NOT NULL GROUP BY card_id ORDER BY card_id",
        (demand_id,)).fetchall()
    null_card = c.execute(
        "SELECT count(*) n, coalesce(sum(input_tokens),0) i, coalesce(sum(output_tokens),0) o, "
        "coalesce(sum(cache_read),0) cr, coalesce(sum(cache_write),0) cw "
        "FROM runs WHERE demand_id=? AND card_id IS NULL", (demand_id,)).fetchone()
    runs_missing = None if member_rows else (
        "sem execuções (runs) registradas para calcular tokens e custo estimado")

    by_member: dict = {}
    for r in member_rows:
        tok = _token_totals(r["i"], r["o"], r["cr"], r["cw"])
        cost, missing = _estimate_cost(tok, table)
        by_member[r["agent"]] = {"agent": r["agent"], "calls": int(r["n"]), "tokens": tok,
                                 "total_tokens": _tokens_total(tok), "cost": cost, "missing": missing}

    by_card: dict = {}
    for r in card_rows:
        cid = r["card_id"]
        tok = _token_totals(r["i"], r["o"], r["cr"], r["cw"])
        cost, missing = _estimate_cost(tok, table)
        card = c.execute("SELECT title, assignee FROM cards WHERE id=? AND demand_id=?",
                         (cid, demand_id)).fetchone()
        by_card[cid] = {"card_id": cid, "title": card["title"] if card else None,
                        "assignee": card["assignee"] if card else None,
                        "calls": int(r["n"]), "tokens": tok, "total_tokens": _tokens_total(tok),
                        "cost": cost, "missing": missing}

    unattributed = None
    if null_card is not None and int(null_card["n"] or 0) > 0:
        tok = _token_totals(null_card["i"], null_card["o"], null_card["cr"], null_card["cw"])
        cost, missing = _estimate_cost(tok, table)
        unattributed = {"calls": int(null_card["n"]), "tokens": tok, "total_tokens": _tokens_total(tok),
                        "cost": cost, "missing": missing}
    card_missing = None
    if runs_missing is None and not by_card:
        card_missing = "nenhuma execução (runs) com card_id para custo estimado por card"

    total_tokens = sum(v["total_tokens"] for v in by_member.values()) if by_member else None
    total_cost = None
    total_missing = None
    if table is None:
        total_missing = table_missing
    elif runs_missing is not None:
        total_missing = runs_missing
    else:
        costs = [v["cost"] for v in by_member.values()]
        if any(v is None for v in costs):
            reasons = [v["missing"] for v in by_member.values() if v["missing"]]
            total_missing = _capped_join(dict.fromkeys(reasons)) or "custo incompleto: execuções sem preço"
        else:
            total = sum(costs)
            if not _is_finite_number(total):
                total_missing = "custo total excede limite numérico (overflow)"
            else:
                total_cost = total

    return {
        "label": "estimado",
        "table_date": table["date"] if table else None,
        "currency": table.get("currency") if table else None,
        "price_unit": "por 1M tokens",
        "prices": table["prices"] if table else {},
        "table_missing": table_missing,
        "runs_missing": runs_missing,
        "card_missing": card_missing,
        "by_card": by_card,
        "by_member": by_member,
        "unattributed": unattributed,
        "total_tokens": total_tokens,
        "total_cost": total_cost,
        "total_missing": total_missing,
    }


def compute(store: Store, demand_id: str) -> dict:
    c = store.conn
    d = c.execute("SELECT * FROM demands WHERE id=?", (demand_id,)).fetchone()
    phase_rows = c.execute("SELECT from_state, to_state, created_at FROM transitions WHERE demand_id=? AND card_id IS NULL "
                           "ORDER BY id", (demand_id,)).fetchall()
    durations: dict = {}
    for a, b in zip(phase_rows, phase_rows[1:]):
        durations[a["to_state"]] = durations.get(a["to_state"], 0.0) + (b["created_at"] - a["created_at"])

    human_wait = _human_wait_s(store, demand_id)

    card_tr = c.execute("SELECT card_id, from_state, to_state FROM transitions WHERE demand_id=? AND card_id IS NOT NULL",
                        (demand_id,)).fetchall()
    dev_qa = sum(1 for r in card_tr if (r["from_state"], r["to_state"]) == ("qa", "dev"))
    sec_ret = sum(1 for r in card_tr if (r["from_state"], r["to_state"]) == ("security", "dev"))
    reached = {r["card_id"] for r in card_tr if r["to_state"] == "validation"}
    bounced = {r["card_id"] for r in card_tr if (r["from_state"], r["to_state"]) == ("qa", "dev")}
    fpy = (len(reached - bounced) / len(reached)) if reached else None

    claims: dict = defaultdict(lambda: defaultdict(int))
    for r in c.execute("SELECT agent, coalesce(verdict,'unchecked') v, count(*) n FROM claims WHERE demand_id=? "
                       "GROUP BY agent, v", (demand_id,)):
        claims[r["agent"]][r["v"]] = r["n"]

    tokens = None
    runs = c.execute("SELECT agent, sum(input_tokens) i, sum(output_tokens) o, "
                     "sum(cache_read) cr, sum(cache_write) cw, count(*) n "
                     "FROM runs WHERE demand_id=? GROUP BY agent", (demand_id,)).fetchall()
    if runs:
        tokens = {r["agent"]: {"input": r["i"], "output": r["o"], "cache_read": r["cr"], "cache_write": r["cw"],
                               "calls": r["n"]} for r in runs}
    fails = {r["status"]: r["n"] for r in c.execute(
        "SELECT status, count(*) n FROM runs WHERE demand_id=? GROUP BY status", (demand_id,))}
    proxy = c.execute("SELECT count(*) FROM decisions WHERE demand_id=? AND by_proxy=1", (demand_id,)).fetchone()[0]
    metrics = compute_metrics(store, demand_id)
    return {
        "demand": {"id": demand_id, "title": d["title"] if d else None, "track": d["track"] if d else None,
                   "status": d["status"] if d else None},
        "phase_durations_s": durations or None,
        "human_wait_s": human_wait,
        "dev_qa_loops": dev_qa,
        "security_returns": sec_ret,
        "fpy": fpy,
        "claims": {a: dict(v) for a, v in claims.items()} or None,
        "tokens": tokens,
        "operational_failures": fails.get("operational_failure", 0) if runs else None,
        "quality_failures": dev_qa + sec_ret,  # rework: cards sent back to dev by QA or security
        "by_proxy_decisions": proxy,
        "learning": _latest_learning(store, demand_id),
        "metrics": metrics,
        "excluded_from_metrics": metrics["excluded"],
        "excluded_reasons": metrics["excluded_reasons"],
        "flow_funnel": compute_flow_funnel(store, demand_id),
        "estimated_cost": compute_estimated_cost(store, demand_id),
    }


def kit_history(store: Store, demand_id: str | None = None) -> list[dict]:
    """Self-audit history: demands marked is_kit_cycle=1, with their cycle snapshot when recorded."""
    sql = ("SELECT d.id AS demand_id, d.title, d.track, d.phase, d.status, "
           "s.id AS snapshot_id, s.created_at AS snapshot_at, "
           "s.prd_md IS NOT NULL AS has_prd, s.trd_md IS NOT NULL AS has_trd, "
           "s.report_html IS NOT NULL AS has_report, s.decisions_json "
           "FROM demands d LEFT JOIN cycle_snapshots s ON s.demand_id=d.id "
           "WHERE d.is_kit_cycle=1")
    args: list = []
    if demand_id is not None:
        sql += " AND d.id=?"
        args.append(demand_id)
    sql += " ORDER BY d.created_at, s.created_at"
    out = []
    for r in store.conn.execute(sql, args).fetchall():
        row = dict(r)
        raw = row.pop("decisions_json", None)
        try:
            decisions = json.loads(raw) if raw else []
        except (ValueError, TypeError):  # FINDING-L20: corrupt blobs count as zero, never crash
            decisions = []
        row["has_prd"] = bool(row["has_prd"])
        row["has_trd"] = bool(row["has_trd"])
        row["has_report"] = bool(row["has_report"])
        row["decision_count"] = len(decisions) if isinstance(decisions, list) else 0
        out.append(row)
    return out


COLUMN_ORDER = ("planned", "dev", "security", "qa", "validation", "done")
COLUMN_LABELS_PT = {
    "planned": "Planejado", "dev": "Desenvolvimento", "security": "Segurança",
    "qa": "QA", "validation": "Validação", "done": "Concluído",
}


def compute_project_health(store: Store, project_id: str | None = None) -> dict:
    """Compute health metrics for all three views: per initiative, per member, global.

    project_id=None → aggregates every project.
    """
    c = store.conn
    if project_id:
        demand_rows = c.execute(
            "SELECT d.id, d.title, d.track, d.status, d.phase "
            "FROM demands d WHERE d.project_id=? ORDER BY d.created_at",
            (project_id,)).fetchall()
    else:
        demand_rows = c.execute(
            "SELECT d.id, d.title, d.track, d.status, d.phase "
            "FROM demands d ORDER BY d.created_at").fetchall()

    initiatives: list[dict] = []
    for d in demand_rows:
        did = d["id"]
        base = compute(store, did)
        cards_by_col = {r["column_name"]: r["n"] for r in c.execute(
            "SELECT column_name, count(*) n FROM cards WHERE demand_id=? AND level!='epic' GROUP BY column_name",
            (did,)).fetchall()}
        first_tr = c.execute("SELECT min(created_at) FROM transitions WHERE demand_id=?", (did,)).fetchone()[0]
        last_tr = c.execute("SELECT max(created_at) FROM transitions WHERE demand_id=?", (did,)).fetchone()[0]
        cycle_time_s = (last_tr - first_tr) if (first_tr is not None and last_tr is not None) else None
        total_cards = sum(cards_by_col.values())
        done_cards = cards_by_col.get("done", 0)
        initiatives.append({
            "id": did,
            "title": d["title"],
            "track": d["track"],
            "status": d["status"],
            "phase": d["phase"],
            "cards_by_column": cards_by_col,
            "total_cards": total_cards,
            "done_cards": done_cards,
            "rework": base.get("quality_failures") or 0,
            "operational_failures": base.get("operational_failures") or 0,
            "human_wait_s": base.get("human_wait_s"),
            "cycle_time_s": cycle_time_s,
        })

    # Per member: aggregate by assignee (cards) + agent (claims, runs)
    demand_ids = [d["id"] for d in demand_rows]
    if not demand_ids:
        member_map: dict = {}
    else:
        placeholders = ",".join("?" * len(demand_ids))
        # Cards by assignee + column
        member_map = {}
        for r in c.execute(
                f"SELECT assignee, column_name, count(*) n FROM cards "
                f"WHERE demand_id IN ({placeholders}) AND level!='epic' AND assignee IS NOT NULL "
                f"GROUP BY assignee, column_name", demand_ids).fetchall():
            ag = r["assignee"]
            if ag not in member_map:
                member_map[ag] = {"cards_by_column": {}, "claims": {}, "tokens": None,
                                   "operational_failures": 0}
            member_map[ag]["cards_by_column"][r["column_name"]] = (
                member_map[ag]["cards_by_column"].get(r["column_name"], 0) + r["n"])
        # Claims per agent
        from collections import defaultdict
        for r in c.execute(
                f"SELECT agent, coalesce(verdict,'unchecked') v, count(*) n FROM claims "
                f"WHERE demand_id IN ({placeholders}) GROUP BY agent, v", demand_ids).fetchall():
            ag = r["agent"]
            if ag not in member_map:
                member_map[ag] = {"cards_by_column": {}, "claims": {}, "tokens": None,
                                   "operational_failures": 0}
            member_map[ag]["claims"][r["v"]] = member_map[ag]["claims"].get(r["v"], 0) + r["n"]
        # Tokens + operational failures per agent
        for r in c.execute(
                f"SELECT agent, sum(input_tokens) i, sum(output_tokens) o, sum(cache_read) cr, "
                f"sum(cache_write) cw, count(*) n, "
                f"sum(CASE WHEN status='operational_failure' THEN 1 ELSE 0 END) op_fail "
                f"FROM runs WHERE demand_id IN ({placeholders}) GROUP BY agent", demand_ids).fetchall():
            ag = r["agent"]
            if ag not in member_map:
                member_map[ag] = {"cards_by_column": {}, "claims": {}, "tokens": None,
                                   "operational_failures": 0}
            member_map[ag]["tokens"] = {
                "input": r["i"], "output": r["o"],
                "cache_read": r["cr"], "cache_write": r["cw"], "calls": r["n"],
            }
            member_map[ag]["operational_failures"] = r["op_fail"] or 0

    # Global aggregate
    total_demands = len(initiatives)
    active_demands = sum(1 for i in initiatives if i["status"] == "open")
    done_demands = sum(1 for i in initiatives if i["status"] == "ready_for_merge")
    total_rework = sum(i["rework"] for i in initiatives)
    total_op_fails = sum(i["operational_failures"] for i in initiatives)
    total_hw = sum(i["human_wait_s"] for i in initiatives if i["human_wait_s"] is not None)
    agg_col: dict = {}
    for i in initiatives:
        for col, n in i["cards_by_column"].items():
            agg_col[col] = agg_col.get(col, 0) + n

    return {
        "initiatives": initiatives,
        "members": member_map,
        "global": {
            "total_demands": total_demands,
            "active_demands": active_demands,
            "done_demands": done_demands,
            "total_rework": total_rework,
            "total_operational_failures": total_op_fails,
            "total_human_wait_s": total_hw if any(
                i["human_wait_s"] is not None for i in initiatives) else None,
            "cards_by_column": agg_col,
        },
    }


def _health_badge(value, low=1, high=3) -> str:
    """Return a CSS class name for a numeric health indicator (green/yellow/red)."""
    if value is None:
        return "badge-neutral"
    if value <= low:
        return "badge-ok"
    if value <= high:
        return "badge-warn"
    return "badge-bad"


_HEALTH_CSS = """\
  :root {
    --bg: var(--background, #0f1115);
    --fg: var(--foreground, #e6e8ee);
    --muted: var(--muted-foreground, #8b93a7);
    --link: var(--accent, #7c9cff);
    --line: var(--border, #2a2f3a);
    --panel: var(--card, #171a21);
    --panel2: color-mix(in srgb, var(--fg) 6%, var(--panel));
    --ok: #22c55e; --warn: #f59e0b; --bad: #ef4444; --neutral: var(--muted);
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--fg);
    font: 14px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  .page { max-width: 1100px; margin: 0 auto; padding: 24px 20px 48px; display: grid; gap: 16px; }
  .card { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 16px 18px; }
  h1 { margin: 0 0 10px; font-size: 21px; line-height: 1.3; }
  h2 { margin: 0 0 12px; font-size: 13px; text-transform: uppercase; letter-spacing: .8px; color: var(--muted); }
  h3 { margin: 18px 0 8px; font-size: 13px; color: var(--muted); }
  .table-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
  th { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .5px; font-weight: 600; }
  tbody tr:last-child td { border-bottom: 0; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .meta { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px 16px; margin: 0 0 14px; }
  .meta dt { font-size: 11px; text-transform: uppercase; letter-spacing: .6px; color: var(--muted); }
  .meta dd { margin: 2px 0 0; }
  .metrics { list-style: none; margin: 0; padding: 0; display: grid;
    grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 8px 14px; }
  .metrics li { display: flex; justify-content: space-between; gap: 10px;
    padding: 7px 10px; background: var(--panel2); border: 1px solid var(--line); border-radius: 8px; }
  .metrics span { color: var(--muted); }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }
  .badge-ok { background: color-mix(in srgb, var(--ok) 15%, transparent); color: var(--ok); }
  .badge-warn { background: color-mix(in srgb, var(--warn) 15%, transparent); color: var(--warn); }
  .badge-bad { background: color-mix(in srgb, var(--bad) 15%, transparent); color: var(--bad); }
  .badge-neutral { background: color-mix(in srgb, var(--neutral) 15%, transparent); color: var(--neutral); }
  @media (max-width: 640px) {
    .page { padding: 14px 12px 32px; }
    .card { padding: 13px 12px; }
    h1 { font-size: 18px; }
  }"""


def render_health_html(data: dict) -> str:
    """Render the three-view health page as a self-contained HTML5 page (no CDN, no external deps)."""
    from html import escape as _esc

    def esc(v) -> str:
        return _esc(str(v) if v is not None else DASH)

    def fmt_s(v) -> str:
        """Format seconds as h:mm:ss or DASH."""
        if v is None:
            return DASH
        v = float(v)
        h = int(v // 3600)
        m = int((v % 3600) // 60)
        s = int(v % 60)
        if h:
            return f"{h}h {m:02d}m"
        if m:
            return f"{m}m {s:02d}s"
        return f"{s}s"

    initiatives = data.get("initiatives") or []
    members = data.get("members") or {}
    glob = data.get("global") or {}

    # --- Global summary section ---
    g_metrics = [
        ("Total de iniciativas", esc(glob.get("total_demands", 0))),
        ("Iniciativas ativas", esc(glob.get("active_demands", 0))),
        ("Iniciativas concluídas", esc(glob.get("done_demands", 0))),
        ("Retrabalho total (cards devolvidos)", esc(glob.get("total_rework", 0))),
        ("Falhas operacionais totais", esc(glob.get("total_operational_failures", 0))),
        ("Espera humana total", esc(fmt_s(glob.get("total_human_wait_s")))),
    ]
    g_metric_items = "".join(
        f"<li><span>{label}</span><strong class=\"num\">{value}</strong></li>"
        for label, value in g_metrics)
    g_col = glob.get("cards_by_column") or {}
    g_col_rows = "".join(
        f"<tr><td>{esc(COLUMN_LABELS_PT.get(col, col))}</td><td class=\"num\">{esc(g_col.get(col, 0))}</td></tr>"
        for col in COLUMN_ORDER if col in g_col)
    if not g_col_rows:
        g_col_rows = f"<tr><td>{DASH}</td><td class=\"num\">{DASH}</td></tr>"

    global_section = f"""
  <section class="card">
    <h2>Saúde global</h2>
    <ul class="metrics">{g_metric_items}</ul>
    <h3>Cards por coluna (todos os projetos)</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Coluna</th><th class="num">Total</th></tr></thead>
        <tbody>{g_col_rows}</tbody>
      </table>
    </div>
  </section>"""

    # --- Per initiative section ---
    if initiatives:
        i_head = ("<tr><th>Iniciativa</th><th>Trilha</th><th>Fase</th><th>Status</th>"
                  + "".join(f"<th class=\"num\">{esc(COLUMN_LABELS_PT.get(c, c))}</th>" for c in COLUMN_ORDER)
                  + "<th class=\"num\">Retrabalho</th><th class=\"num\">Falhas op.</th>"
                  + "<th class=\"num\">Espera humana</th><th class=\"num\">Tempo de ciclo</th></tr>")
        i_rows = ""
        for ini in initiatives:
            cbc = ini.get("cards_by_column") or {}
            rw = ini.get("rework") or 0
            rw_badge = f'<span class="badge {_health_badge(rw)}">{rw}</span>'
            opf = ini.get("operational_failures") or 0
            opf_badge = f'<span class="badge {_health_badge(opf)}">{opf}</span>'
            status_label = STATUS_LABELS.get(ini.get("status", ""), ini.get("status", DASH))
            track_label = TRACK_LABELS.get(ini.get("track", ""), ini.get("track") or DASH)
            phase_label = PHASE_LABELS.get(ini.get("phase", ""), ini.get("phase") or DASH)
            col_cells = "".join(
                f"<td class=\"num\">{esc(cbc.get(col, 0)) if col in cbc else DASH}</td>"
                for col in COLUMN_ORDER)
            i_rows += (
                f"<tr><td title=\"{esc(ini['id'])}\">{esc(ini['title'] or DASH)}</td>"
                f"<td>{esc(track_label)}</td><td>{esc(phase_label)}</td><td>{esc(status_label)}</td>"
                f"{col_cells}"
                f"<td class=\"num\">{rw_badge}</td>"
                f"<td class=\"num\">{opf_badge}</td>"
                f"<td class=\"num\">{esc(fmt_s(ini.get('human_wait_s')))}</td>"
                f"<td class=\"num\">{esc(fmt_s(ini.get('cycle_time_s')))}</td></tr>")
    else:
        i_head = "<tr><th>Iniciativa</th></tr>"
        i_rows = f"<tr><td>{DASH}</td></tr>"

    initiative_section = f"""
  <section class="card">
    <h2>Saúde por iniciativa</h2>
    <div class="table-wrap">
      <table>
        <thead>{i_head}</thead>
        <tbody>{i_rows}</tbody>
      </table>
    </div>
  </section>"""

    # --- Per member section ---
    if members:
        m_head = ("<tr><th>Membro (agente)</th>"
                  + "".join(f"<th class=\"num\">{esc(COLUMN_LABELS_PT.get(c, c))}</th>" for c in COLUMN_ORDER)
                  + "<th class=\"num\">Claims verif.</th><th class=\"num\">Claims tot.</th>"
                  + "<th class=\"num\">Tokens (saída)</th><th class=\"num\">Falhas op.</th></tr>")
        m_rows = ""
        for agent, md in sorted(members.items()):
            cbc = md.get("cards_by_column") or {}
            claims = md.get("claims") or {}
            verified = claims.get("verified", 0)
            total_claims = sum(claims.values())
            tok = md.get("tokens") or {}
            out_tok = tok.get("output", DASH)
            opf = md.get("operational_failures") or 0
            col_cells = "".join(
                f"<td class=\"num\">{esc(cbc.get(col, 0)) if col in cbc else DASH}</td>"
                for col in COLUMN_ORDER)
            m_rows += (
                f"<tr><td>{esc(agent)}</td>{col_cells}"
                f"<td class=\"num\">{esc(verified)}</td>"
                f"<td class=\"num\">{esc(total_claims) if total_claims else DASH}</td>"
                f"<td class=\"num\">{esc(out_tok)}</td>"
                f"<td class=\"num\">{esc(opf)}</td></tr>")
    else:
        m_head = "<tr><th>Membro (agente)</th></tr>"
        m_rows = f"<tr><td>{DASH}</td></tr>"

    member_section = f"""
  <section class="card">
    <h2>Saúde por membro</h2>
    <div class="table-wrap">
      <table>
        <thead>{m_head}</thead>
        <tbody>{m_rows}</tbody>
      </table>
    </div>
  </section>"""

    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Saúde do projeto — Now U See Me</title>
<style>
{_HEALTH_CSS}
</style>
</head>
<body>
<main class="page">
  <header class="card">
    <h1>Saúde do projeto — Now U See Me</h1>
    <p style="margin:0;color:var(--muted);font-size:13px">
      Todos os números calculados por código a partir do banco de dados. <code>—</code> = sem dados.
    </p>
  </header>
{global_section}
{initiative_section}
{member_section}
  <section class="card">
    <h2>Metodologia e limitações</h2>
    <ul style="margin:0;padding-left:20px;color:var(--muted)">
      <li>Dados somente leitura do banco Now U See Me; nenhuma estimativa de modelo.</li>
      <li><code>—</code> significa sem dados, não zero.</li>
      <li>Retrabalho = cards devolvidos ao dev por QA ou segurança.</li>
      <li>Falhas operacionais = runs com status=operational_failure.</li>
      <li>Espera humana = tempo entre publicação do documento e decisão do operador.</li>
    </ul>
  </section>
</main>
</body>
</html>
"""


def render_kit_history(rows: list[dict]) -> str:
    """pt-BR Markdown table of the kit self-audit cycles (no snapshot -> '—')."""
    lines = ["# Histórico de ciclos do kit", ""]
    if not rows:
        lines.append("Nenhum ciclo do kit registrado.")
        return "\n".join(lines) + "\n"
    lines += ["| Demanda | Título | Trilha | Status | Snapshot | PRD | TRD | Relatório | Decisões |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        has_snap = r.get("snapshot_id") is not None
        lines.append(
            f"| {_md(r['demand_id'])} | {_md(r['title'] or DASH)} | {_fmt(r.get('track'))} | {_fmt(r.get('status'))} | "  # L19
            f"{_fmt(r.get('snapshot_id'))} | {'sim' if r.get('has_prd') else DASH} | "
            f"{'sim' if r.get('has_trd') else DASH} | {'sim' if r.get('has_report') else DASH} | "
            f"{r['decision_count'] if has_snap else DASH} |")
    return "\n".join(lines) + "\n"


def _fmt(v) -> str:
    if v is None:
        return DASH
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def _md(value) -> str:
    """Escape DB text for Markdown cells: HTML entities plus pipes/newlines neutralized."""
    if value is None:
        return DASH
    return escape(str(value), quote=False).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _fmt_cost(value) -> str:
    if value is None:
        return DASH
    return f"{float(value):.6f}"


def _flow_funnel_markdown(flow: dict) -> list:
    """pt-BR Markdown block for the #92 flow funnel (per demand and per card)."""
    if not flow:
        return []
    out: list = ["", "### Funil de fluxo (por card e demanda)", "",
                 "| Estágio (demanda) | Segundos | Falta instrumentar |", "|---|---|---|"]
    demand = flow.get("demand") or {}
    stages = demand.get("stages") or {}
    for key, label in FLOW_STAGE_LABELS:
        st = stages.get(key) or {}
        out.append(f"| {label} | {_fmt(st.get('value'))} | {_md(st.get('missing') or '')} |")
    out += ["", "| Card | Título | Responsável | Dependência (s) | Fila (s) | Execução (s) | Espera humana (s) | Falta instrumentar |",
            "|---|---|---|---|---|---|---|---|"]
    cards = flow.get("cards") or {}
    if cards:
        for cid, c in cards.items():
            notes = "; ".join(v for v in (c.get("missing") or {}).values() if v)
            out.append("| " + " | ".join([
                _md(cid), _md(c.get("title") or DASH), _md(c.get("assignee") or DASH),
                _fmt(c.get("dependency_wait_s")), _fmt(c.get("queue_wait_s")),
                _fmt(c.get("execution_s")), _fmt(c.get("human_wait_s")),
                _md(notes) if notes else "",
            ]) + " |")
    else:
        out.append(f"| {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} |")
    if demand.get("cycle_missing"):
        out.append(f"- Ciclo da demanda: {DASH} {_md(demand.get('cycle_missing'))}")
    return out


def _estimated_cost_markdown(est: dict) -> list:
    """pt-BR Markdown block for the #100 estimated cost, always labelled 'estimado' with table date."""
    out: list = ["", "## Custo estimado (estimado)", ""]
    if not est:
        out.append(f"- {DASH} tabela de preços ausente em meta (metrics.price_table)")
        return out
    if est.get("table_date"):
        currency = f" ({_md(est.get('currency'))})" if est.get("currency") else ""
        out.append(f"- Rótulo: **estimado** · tabela local de preços de {_md(est.get('table_date'))}{currency} · "
                   f"preço {_md(est.get('price_unit') or 'por 1M tokens')} · não é custo real cobrado.")
    else:
        out.append(f"- {DASH} {_md(est.get('table_missing') or 'tabela de preços ausente em meta (metrics.price_table)')}")
    if est.get("runs_missing"):
        out.append(f"- {DASH} {_md(est['runs_missing'])}")
    if est.get("card_missing"):
        out.append(f"- {DASH} {_md(est['card_missing'])}")
    out += ["", "### Custo estimado por card", "",
            "| Card | Título | Responsável | chamadas | entrada | saída | cache leitura | cache escrita | Custo estimado |",
            "|---|---|---|---|---|---|---|---|---|"]
    by_card = est.get("by_card") or {}
    if by_card:
        for cid, e in by_card.items():
            t = e.get("tokens") or {}
            cost_txt = _fmt_cost(e.get("cost"))
            if e.get("cost") is not None and est.get("currency"):
                cost_txt += f" {_md(est.get('currency'))}"
            out.append("| " + " | ".join([
                _md(cid), _md(e.get("title") or DASH), _md(e.get("assignee") or DASH),
                str(e.get("calls", 0)), _fmt(t.get("input")), _fmt(t.get("output")),
                _fmt(t.get("cache_read")), _fmt(t.get("cache_write")), cost_txt,
            ]) + " |")
    else:
        out.append(f"| {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} |")
    if not est.get("table_missing"):
        for cid, e in by_card.items():
            if e.get("missing"):
                out.append(f"- Card {_md(cid)} sem custo: {DASH} {_md(e['missing'])}")
    un = est.get("unattributed")
    if un:
        out.append(f"- Execuções sem card_id (não atribuídas por card): chamadas={un.get('calls')}, "
                   f"tokens={_fmt(un.get('total_tokens'))}, custo estimado={_fmt_cost(un.get('cost'))}"
                   + (f" · {DASH} {_md(un['missing'])}" if un.get("missing") else ""))
    out += ["", "### Custo estimado por membro", "",
            "| Membro | chamadas | entrada | saída | cache leitura | cache escrita | Custo estimado |",
            "|---|---|---|---|---|---|---|"]
    by_member = est.get("by_member") or {}
    if by_member:
        for agent, e in by_member.items():
            t = e.get("tokens") or {}
            cost_txt = _fmt_cost(e.get("cost"))
            if e.get("cost") is not None and est.get("currency"):
                cost_txt += f" {_md(est.get('currency'))}"
            out.append("| " + " | ".join([
                _md(agent), str(e.get("calls", 0)), _fmt(t.get("input")), _fmt(t.get("output")),
                _fmt(t.get("cache_read")), _fmt(t.get("cache_write")), cost_txt,
            ]) + " |")
    else:
        out.append(f"| {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} |")
    if not est.get("table_missing"):
        for agent, e in by_member.items():
            if e.get("missing"):
                out.append(f"- Membro {_md(agent)} sem custo: {DASH} {_md(e['missing'])}")
    total_line = f"- Total estimado: {_fmt_cost(est.get('total_cost'))}"
    if est.get("total_cost") is not None and est.get("currency"):
        total_line += f" {_md(est.get('currency'))}"
    if est.get("table_date"):
        total_line += f" (estimado; tabela de {_md(est.get('table_date'))})"
    out.append(total_line)
    if est.get("total_missing"):
        out.append(f"- {DASH} {_md(est['total_missing'])}")
    return out


def render_markdown(data: dict) -> str:
    d = data["demand"]
    out = [f"# Cycle report — {_md(d['title'] or DASH)}", "",
           f"- Demand: `{_md(d['id'])}` · track: {_md(_fmt(d['track']))} · status: {_md(_fmt(d['status']))}",
           f"- Decisions taken by proxy (not by the operator): {data['by_proxy_decisions']}", "",
           "## Flow", "", "| Phase | Seconds |", "|---|---|"]
    for k, v in (data["phase_durations_s"] or {}).items():
        out.append(f"| {k} | {_fmt(v)} |")
    if not data["phase_durations_s"]:
        out.append(f"| {DASH} | {DASH} |")
    out += ["", f"- Human wait at gates (s): {_fmt(data['human_wait_s'])}",
            f"- Dev ↔ QA loops: {data['dev_qa_loops']}", f"- Security returns to dev: {data['security_returns']}",
            f"- First-pass yield in QA: {_fmt(data['fpy'])}",
            f"- Operational failures (crash/limit/timeout): {_fmt(data['operational_failures'])} · Quality failures (rework): {_fmt(data['quality_failures'])}"]
    out += _flow_funnel_markdown(data.get("flow_funnel") or {})
    out += ["", "## Verified claims", "", "| Agent | verified | contradicted | unverifiable | no_evidence | unchecked |",
            "|---|---|---|---|---|---|"]
    for agent, v in (data["claims"] or {}).items():
        out.append(f"| {_md(agent)} | " + " | ".join(str(v.get(k, 0)) for k in
                                               ("verified", "contradicted", "unverifiable", "no_evidence", "unchecked")) + " |")
    if not data["claims"]:
        out.append(f"| {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} |")
    out += ["", "## Tokens", "", "| Agent | calls | input | output | cache read | cache write |", "|---|---|---|---|---|---|"]
    for agent, v in (data["tokens"] or {}).items():
        out.append(f"| {_md(agent)} | {v['calls']} | {_fmt(v['input'])} | {_fmt(v['output'])} | {_fmt(v['cache_read'])} | {_fmt(v['cache_write'])} |")
    if not data["tokens"]:
        out.append(f"| {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} |")
    out += _estimated_cost_markdown(data.get("estimated_cost") or {})
    out += _metrics_markdown(data.get("metrics") or {})
    learning = data.get("learning") or {}
    out += ["", "## Learning opportunities", ""]
    for key, _, en in LEARNING_SECTIONS:
        out.append(f"### {en}")
        items = learning.get(key) or []
        out += [f"- {_md(item)}" for item in items] if items else [f"- {DASH}"]  # FINDING-L14
        out.append("")
    out += ["## Methodology & limitations", "",
            "- Every number above is computed by code from the Now U See Me database; no model estimates numbers.",
            "- `—` means there is no data, not zero.",
            "- Verified claims only cover statements the agents registered; unregistered statements are not measured.",
            "- Production metrics (deploys, incidents) are out of the kit's reach: the flow ends at ready-for-merge.",
            "- Flow funnel stages come from card_deps, dispatcher_items, transitions, documents and decisions only; missing instrumentation renders as `—` naming the missing source.",
            "- Estimated cost is always 'estimado': tokens from runs x a LOCAL dated price table in meta; no default prices (missing table renders as `—`)."]
    return "\n".join(out) + "\n"


def _esc(value) -> str:
    return escape(str(value), quote=True)


def _label(mapping: dict, value) -> str:
    if value is None:
        return DASH
    return _esc(mapping.get(value, value))


def _fmt_html(value) -> str:
    return _esc(_fmt(value))


def _status_badge(status: str) -> str:
    labels = {"good": ("bom", "badge-ok"), "warn": ("atenção", "badge-warn"),
              "bad": ("ruim", "badge-bad"), "neutral": ("—", "badge-neutral"),
              "missing": ("sem dados", "badge-neutral"), "out_of_reach": ("fora do alcance", "badge-neutral")}
    text, cls = labels.get(status, (DASH, "badge-neutral"))
    return f'<span class="badge {cls}">{_esc(text)}</span>'


def _fmt_metric_value(value, unit: str = "") -> str:
    if value is None:
        return DASH
    txt = _fmt(value)
    if unit:
        return f"{txt} {unit}"
    return txt


def _glossary_tooltip_map(glossary: list) -> dict:
    return {item["key"]: item.get("tooltip") or item.get("formula") or item["term"] for item in glossary}


def _metrics_markdown(m: dict) -> list:
    """pt-BR Markdown block with the adapted metrics (values from the DB, — when missing)."""
    out: list = []
    if not m:
        return out
    if m.get("excluded"):
        out += ["", "## Métricas", "", f"- Demanda excluída das métricas: {_md(', '.join(m.get('excluded_reasons') or []))}"]
    out += ["", "## DORA adaptado (5 métricas)", "", "| Métrica | Valor | Status | Falta instrumentar |", "|---|---|---|---|"]
    for e in m.get("dora") or []:
        val = _fmt_metric_value(e.get("value"), e.get("unit") or "")
        out.append(f"| {_md(e.get('label'))} | {val} | {_md(e.get('band_status') or e.get('status'))} | {_md(e.get('missing') or '')} |")
    out += ["", "## SPACE adaptado", "", "| Dimensão | Valor | Falta instrumentar |", "|---|---|---|"]
    for e in m.get("space") or []:
        if e.get("status") == "ok" and isinstance(e.get("value"), dict):
            val = "; ".join(f"{k}={_fmt(v)}" for k, v in e["value"].items())
        else:
            val = DASH
        out.append(f"| {_md(e.get('label'))} | {_md(val)} | {_md(e.get('missing') or '')} |")
    out += ["", "## Percentis de tempo de ciclo (p50/p80/p90/p95)", ""]
    pct = m.get("percentiles") or {}
    for scope_name, scope_key in (("Fase", "phase"), ("Agente", "agent")):
        out += [f"### {scope_name}", "", "| Nome | n | p50 | p80 | p90 | p95 |", "|---|---|---|---|---|---|"]
        rows = pct.get(scope_key) or {}
        if rows:
            for name, v in rows.items():
                label = PHASE_LABELS.get(name, name) if scope_key == "phase" else name
                out.append(f"| {_md(label)} | {v['n']} | {_fmt(v['p50'])} | {_fmt(v['p80'])} | {_fmt(v['p90'])} | {_fmt(v['p95'])} |")
        else:
            out.append(f"| {DASH} | {DASH} | {DASH} | {DASH} | {DASH} | {DASH} |")
        out.append("")
    trend = m.get("trend") or {}
    out += ["## Tendência diária e 7 dias", ""]
    if trend.get("missing"):
        out.append(f"- {_md(trend['missing'])}")
    else:
        out += ["| Data (UTC) | Entregas | Retrabalho |", "|---|---|---|"]
        for day in trend.get("daily") or []:
            out.append(f"| {day['date']} | {day['deliveries']} | {day['rework']} |")
        for label, key in (("Últimos 7 dias", "last_7d"), ("7 dias anteriores", "previous_7d")):
            w = trend.get(key) or {}
            out.append(f"- {label}: entregas={w.get('deliveries', DASH)}, retrabalho={w.get('rework', DASH)}, "
                       f"mediana de ciclo={_fmt(w.get('median_cycle_s'))} s")
    aut = m.get("autonomy") or {}
    out += ["", "## Autonomia do operador", "",
            f"- Toques totais: {_fmt(aut.get('total_touches'))} (mensagens={_fmt(aut.get('operator_messages'))}, "
            f"intervenções={_fmt(aut.get('operator_interventions'))}, decisões={_fmt(aut.get('operator_decisions'))}, "
            f"transições={_fmt(aut.get('operator_transitions'))}, card_audits={_fmt(aut.get('operator_card_actions'))})",
            f"- Tempo médio de resposta (s): {_fmt(aut.get('avg_response_s'))}",
            f"- Toques por card concluído: {_fmt(aut.get('touches_per_done_card'))}"]
    est = m.get("estimate_vs_actual") or {}
    out += ["", "## Estimativa x realizado", ""]
    if est.get("missing"):
        out.append(f"- {_md(est['missing'])}")
    else:
        out += ["| Classe | n | Mediana real (s) | Meta (s) | Razão | Veredito |", "|---|---|---|---|---|---|"]
        for cls, v in (est.get("classes") or {}).items():
            out.append(f"| {_md(cls)} | {v['n']} | {_fmt(v['median_actual_s'])} | {_fmt(v['target_s'])} | "
                       f"{_fmt(v['ratio'])} | {_md(v['verdict'])} |")
    sc = m.get("scout_vs_diff") or {}
    out += ["", "## Previsto pelo scout x diff real", ""]
    if not sc.get("available"):
        out.append(f"- {_md(sc.get('missing') or DASH)}")
    else:
        out += [f"- Precisão: {_fmt(sc.get('precision'))} · Recall: {_fmt(sc.get('recall'))}",
                f"- Casados: {_md(', '.join(sc.get('matched') or []) or DASH)}",
                f"- Previstos ausentes no diff: {_md(', '.join(sc.get('missing_in_actual') or []) or DASH)}",
                f"- Inesperados no diff: {_md(', '.join(sc.get('unexpected') or []) or DASH)}"]
    lt = m.get("lead_tail") or {}
    out += ["", "## Diagnóstico de cauda de lead time", ""]
    if lt.get("missing"):
        out.append(f"- {_md(lt['missing'])}")
    for line in lt.get("narrative") or []:
        out.append(f"- {_md(line)}")
    out += ["", "## Glossário com fórmula", ""]
    for item in m.get("glossary") or []:
        out.append(f"- **{_md(item['term'])}**: {_md(item['formula'])}")
    return out


def _metrics_sections_html(m: dict) -> str:
    """Render the new metric sections as self-contained HTML (escaped, pt-BR, no external deps)."""
    if not m:
        m = {}
    glossary = m.get("glossary") or list(GLOSSARY)
    tips = _glossary_tooltip_map(glossary)
    sections: list = []

    if m.get("excluded"):
        reasons = _esc(", ".join(m.get("excluded_reasons") or []))
        sections.append(f"""
  <section class="card">
    <h2>Métricas</h2>
    <p class="notes">Demanda excluída das métricas: {reasons}. Números não entram nos agregados (denylist + is_kit_cycle).</p>
  </section>""")

    # DORA
    dora_items = ""
    for e in m.get("dora") or []:
        val = _esc(_fmt_metric_value(e.get("value"), e.get("unit") or "")) if e.get("status") == "ok" else DASH
        if e.get("status") == "out_of_reach":
            val = DASH
            extra = f' <small class="missing">{_esc(e.get("missing") or "")}</small>'
            badge = _status_badge("out_of_reach")
        elif e.get("status") == "missing":
            extra = f' <small class="missing">{_esc(e.get("missing") or "")}</small>'
            badge = _status_badge("missing")
        else:
            extra = ""
            badge = _status_badge(e.get("band_status") or "neutral")
        tip = _esc(tips.get(e.get("id"), e.get("label") or ""))
        dora_items += (f'<li title="{tip}"><span>{_esc(e.get("label") or "")}</span>'
                       f'<strong class="num">{val} {badge}</strong>{extra}</li>')
    sections.append(f"""
  <section class="card">
    <h2>DORA adaptado (5 métricas)</h2>
    <ul class="metrics">{dora_items or f'<li><span>{DASH}</span><strong class="num">{DASH}</strong></li>'}</ul>
  </section>""")

    # SPACE
    space_rows = ""
    for e in m.get("space") or []:
        if e.get("status") == "ok" and isinstance(e.get("value"), dict):
            val = "; ".join(f"{k}={_fmt_metric_value(v)}" if v is not None else f"{k}={DASH}"
                            for k, v in e["value"].items())
            missing = ""
        else:
            val = DASH
            missing = e.get("missing") or ""
        space_rows += (f'<tr title="{_esc(tips.get("space", ""))}"><td>{_esc(e.get("label") or "")}</td>'
                       f'<td>{_esc(val)}</td><td class="missing">{_esc(missing) if missing else DASH}</td></tr>')
    if not space_rows:
        space_rows = f'<tr><td>{DASH}</td><td>{DASH}</td><td>{DASH}</td></tr>'
    sections.append(f"""
  <section class="card">
    <h2>SPACE adaptado</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Dimensão</th><th>Valor</th><th>Falta instrumentar</th></tr></thead>
        <tbody>{space_rows}</tbody>
      </table>
    </div>
  </section>""")

    # Percentiles
    pct = m.get("percentiles") or {}
    def pct_rows(scope_key: str) -> str:
        rows = pct.get(scope_key) or {}
        if not rows:
            return f'<tr><td>{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td></tr>'
        html = ""
        for name, v in rows.items():
            label = PHASE_LABELS.get(name, name) if scope_key == "phase" else name
            html += (f'<tr><td>{_esc(label)}</td><td class="num">{_esc(v.get("n"))}</td>'
                     f'<td class="num">{_fmt_html(v.get("p50"))}</td><td class="num">{_fmt_html(v.get("p80"))}</td>'
                     f'<td class="num">{_fmt_html(v.get("p90"))}</td><td class="num">{_fmt_html(v.get("p95"))}</td></tr>')
        return html
    sections.append(f"""
  <section class="card">
    <h2>Percentis de tempo de ciclo (p50/p80/p90/p95)</h2>
    <h3 title="{_esc(tips.get('percentiles', ''))}">Por fase</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Fase</th><th class="num">n</th><th class="num">p50 (s)</th><th class="num">p80 (s)</th><th class="num">p90 (s)</th><th class="num">p95 (s)</th></tr></thead>
        <tbody>{pct_rows("phase")}</tbody>
      </table>
    </div>
    <h3>Por agente (cards concluídos)</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Agente</th><th class="num">n</th><th class="num">p50 (s)</th><th class="num">p80 (s)</th><th class="num">p90 (s)</th><th class="num">p95 (s)</th></tr></thead>
        <tbody>{pct_rows("agent")}</tbody>
      </table>
    </div>
  </section>""")

    # Trend
    trend = m.get("trend") or {}
    if trend.get("missing"):
        trend_html = f'<p class="notes">{_esc(trend.get("missing"))}</p>'
    else:
        daily_rows = "".join(
            f'<tr><td>{_esc(day.get("date"))}</td><td class="num">{_esc(day.get("deliveries"))}</td>'
            f'<td class="num">{_esc(day.get("rework"))}</td></tr>'
            for day in (trend.get("daily") or []))
        if not daily_rows:
            daily_rows = f'<tr><td>{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td></tr>'
        windows = ""
        for label, key in (("Últimos 7 dias", "last_7d"), ("7 dias anteriores", "previous_7d")):
            w = trend.get(key) or {}
            windows += (f'<li><span>{label}</span><strong class="num">entregas {_esc(w.get("deliveries", DASH))} · '
                        f'retrabalho {_esc(w.get("rework", DASH))} · mediana {_fmt_html(w.get("median_cycle_s"))} s</strong></li>')
        trend_html = f"""
    <ul class="metrics">{windows}</ul>
    <h3>Por dia (UTC)</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Data</th><th class="num">Entregas</th><th class="num">Retrabalho</th></tr></thead>
        <tbody>{daily_rows}</tbody>
      </table>
    </div>"""
    sections.append(f"""
  <section class="card">
    <h2 title="{_esc(tips.get('trend', ''))}">Tendência diária e 7 dias</h2>
    {trend_html}
  </section>""")

    # Autonomy
    aut = m.get("autonomy") or {}
    if aut.get("missing"):
        aut_html = f'<p class="notes">{_esc(aut.get("missing"))}</p>'
    else:
        aut_items = [
            ("Toques do operador (total)", _fmt_html(aut.get("total_touches"))),
            ("Mensagens do operador", _fmt_html(aut.get("operator_messages"))),
            ("Intervenções", _fmt_html(aut.get("operator_interventions"))),
            ("Decisões do operador", _fmt_html(aut.get("operator_decisions"))),
            ("Transições por operador", _fmt_html(aut.get("operator_transitions"))),
            ("Ações em cards (auditoria)", _fmt_html(aut.get("operator_card_actions"))),
            ("Tempo médio de resposta (s)", _fmt_html(aut.get("avg_response_s"))),
            ("Toques por card concluído", _fmt_html(aut.get("touches_per_done_card"))),
        ]
        items_html = "".join(f'<li><span>{label}</span><strong class="num">{val}</strong></li>'
                             for label, val in aut_items)
        notes = []
        for key in ("avg_response_missing", "touches_per_done_missing"):
            if aut.get(key):
                notes.append(f'<li>{_esc(aut[key])}</li>')
        band_badge = _status_badge(aut.get("band_status") or "neutral")
        aut_html = (f'<ul class="metrics">{items_html}</ul><p class="notes">Faixa de toques por card: {band_badge}</p>'
                    + (f'<ul class="notes">{"".join(notes)}</ul>' if notes else ""))
    sections.append(f"""
  <section class="card">
    <h2 title="{_esc(tips.get('autonomy', ''))}">Autonomia do operador</h2>
    {aut_html}
  </section>""")

    # Estimate vs actual
    est = m.get("estimate_vs_actual") or {}
    if est.get("missing"):
        est_html = f'<p class="notes">{_esc(est.get("missing"))}</p>'
    else:
        est_rows = ""
        cls_labels = {"low": "P (baixo)", "medium": "M (médio)", "high": "G (alto)"}
        for cls, v in (est.get("classes") or {}).items():
            est_rows += (f'<tr><td>{_esc(cls_labels.get(cls, cls))}</td><td class="num">{_esc(v.get("n"))}</td>'
                         f'<td class="num">{_fmt_html(v.get("median_actual_s"))}</td>'
                         f'<td class="num">{_fmt_html(v.get("target_s"))}</td>'
                         f'<td class="num">{_fmt_html(v.get("ratio"))}</td>'
                         f'<td>{_status_badge(v.get("verdict") or "neutral")}</td></tr>')
        if not est_rows:
            est_rows = f'<tr><td>{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td><td>{DASH}</td></tr>'
        est_html = f"""
    <div class="table-wrap">
      <table>
        <thead><tr><th>Classe</th><th class="num">n</th><th class="num">Mediana real (s)</th><th class="num">Meta (s)</th><th class="num">Razão</th><th>Veredito</th></tr></thead>
        <tbody>{est_rows}</tbody>
      </table>
    </div>"""
    sections.append(f"""
  <section class="card">
    <h2 title="{_esc(tips.get('estimate_vs_actual', ''))}">Estimativa x realizado</h2>
    {est_html}
  </section>""")

    # Scout vs diff
    sc = m.get("scout_vs_diff") or {}
    if not sc.get("available"):
        sc_html = f'<p class="notes">{DASH} {_esc(sc.get("missing") or "")}</p>'
    else:
        def toks(vals):
            return ", ".join(_esc(v) for v in vals) if vals else DASH
        sc_html = f"""
    <ul class="metrics">
      <li><span>Precisão</span><strong class="num">{_fmt_html(sc.get("precision"))}</strong></li>
      <li><span>Recall</span><strong class="num">{_fmt_html(sc.get("recall"))}</strong></li>
    </ul>
    <ul class="notes">
      <li>Casados: {toks(sc.get("matched") or [])}</li>
      <li>Previstos ausentes no diff real: {toks(sc.get("missing_in_actual") or [])}</li>
      <li>Inesperados no diff real: {toks(sc.get("unexpected") or [])}</li>
    </ul>"""
    sections.append(f"""
  <section class="card">
    <h2 title="{_esc(tips.get('scout_vs_diff', ''))}">Previsto pelo scout x diff real</h2>
    {sc_html}
  </section>""")

    # Lead tail
    lt = m.get("lead_tail") or {}
    if lt.get("missing"):
        lt_html = f'<p class="notes">{DASH} {_esc(lt.get("missing"))}</p>'
    else:
        narr = "".join(f"<li>{_esc(line)}</li>" for line in (lt.get("narrative") or []))
        drv_rows = ""
        for drv in lt.get("drivers") or []:
            phase_label = PHASE_LABELS.get(drv.get("slowest_phase"), drv.get("slowest_phase") or DASH)
            drv_rows += (f'<tr><td>{_esc(drv.get("demand_id"))}</td><td>{_esc(drv.get("title") or DASH)}</td>'
                         f'<td class="num">{_fmt_html(drv.get("cycle_s"))}</td>'
                         f'<td class="num">{_fmt_html(drv.get("human_wait_s"))}</td>'
                         f'<td class="num">{_esc(drv.get("rework"))}</td>'
                         f'<td>{_esc(phase_label)} ({_fmt_html(drv.get("slowest_phase_s"))} s)</td></tr>')
        if not drv_rows:
            drv_rows = f'<tr><td>{DASH}</td><td>{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td><td class="num">{DASH}</td><td>{DASH}</td></tr>'
        annex = " (anexo forense)" if lt.get("out_of_band") else ""
        lt_html = f"""
    <p class="notes">p95: {_fmt_html(lt.get("p95_s"))} s {_status_badge(lt.get("band_status") or "neutral")}{_esc(annex)}</p>
    <ul class="notes">{narr}</ul>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Demanda</th><th>Título</th><th class="num">Ciclo (s)</th><th class="num">Espera humana (s)</th><th class="num">Retrabalho</th><th>Fase mais lenta</th></tr></thead>
        <tbody>{drv_rows}</tbody>
      </table>
    </div>"""
    sections.append(f"""
  <section class="card">
    <h2 title="{_esc(tips.get('lead_tail', ''))}">Diagnóstico de cauda de lead time</h2>
    {lt_html}
  </section>""")

    # Glossary
    gloss_rows = "".join(
        f'<tr title="{_esc(item.get("tooltip") or "")}"><td title="{_esc(item.get("tooltip") or "")}">'
        f'<strong>{_esc(item.get("term") or "")}</strong></td>'
        f'<td>{_esc(item.get("formula") or "")}</td></tr>'
        for item in glossary)
    sections.append(f"""
  <section class="card">
    <h2>Glossário com fórmula</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Métrica</th><th>Fórmula</th></tr></thead>
        <tbody>{gloss_rows or f'<tr><td>{DASH}</td><td>{DASH}</td></tr>'}</tbody>
      </table>
    </div>
  </section>""")

    return "".join(sections)


def _flow_funnel_html(flow: dict) -> str:
    """Self-contained HTML for the #92 flow funnel; every DB text is escaped."""
    if not flow:
        return ""
    demand = flow.get("demand") or {}
    stages = demand.get("stages") or {}
    stage_rows = ""
    for key, label in FLOW_STAGE_LABELS:
        st = stages.get(key) or {}
        stage_rows += (f'<tr><td>{_esc(label)}</td><td class="num">{_fmt_html(st.get("value"))}</td>'
                       f'<td class="missing">{_esc(st.get("missing")) if st.get("missing") else DASH}</td></tr>')
    card_rows = ""
    for cid, c in (flow.get("cards") or {}).items():
        notes = "; ".join(v for v in (c.get("missing") or {}).values() if v)
        card_rows += (
            f'<tr><td>{_esc(cid)}</td><td>{_esc(c.get("title") or DASH)}</td>'
            f'<td>{_esc(c.get("assignee") or DASH)}</td>'
            f'<td class="num">{_fmt_html(c.get("dependency_wait_s"))}</td>'
            f'<td class="num">{_fmt_html(c.get("queue_wait_s"))}</td>'
            f'<td class="num">{_fmt_html(c.get("execution_s"))}</td>'
            f'<td class="num">{_fmt_html(c.get("human_wait_s"))}</td>'
            f'<td class="missing">{_esc(notes) if notes else DASH}</td></tr>')
    if not card_rows:
        card_rows = "<tr>" + "".join(f"<td>{DASH}</td>" for _ in range(8)) + "</tr>"
    cycle_line = ""
    if demand.get("cycle_missing"):
        cycle_line = f'<p class="notes">Ciclo da demanda: {DASH} {_esc(demand.get("cycle_missing"))}</p>'
    return f"""
    <h3>Funil de fluxo (por card e demanda)</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Estágio (demanda)</th><th class="num">Segundos</th><th>Falta instrumentar</th></tr></thead>
        <tbody>{stage_rows}</tbody>
      </table>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Card</th><th>Título</th><th>Responsável</th>
          <th class="num">Dependência (s)</th><th class="num">Fila (s)</th>
          <th class="num">Execução (s)</th><th class="num">Espera humana (s)</th>
          <th>Falta instrumentar</th></tr></thead>
        <tbody>{card_rows}</tbody>
      </table>
    </div>{cycle_line}"""


def _estimated_cost_html(est: dict) -> str:
    """Self-contained HTML for the #100 estimated cost, always labelled 'estimado' with table date."""
    if not est:
        return f'<p class="notes">{DASH} tabela de preços ausente em meta (metrics.price_table)</p>'
    if est.get("table_date"):
        cur = f" ({_esc(est.get('currency'))})" if est.get("currency") else ""
        header = (f'<p class="notes"><strong>{_esc(est.get("label") or "estimado")}</strong> · '
                  f'tabela local de preços de {_esc(est.get("table_date"))}{cur} · '
                  f'preço {_esc(est.get("price_unit") or "por 1M tokens")} · não é custo real cobrado.</p>')
    else:
        header = (f'<p class="notes">{DASH} {_esc(est.get("table_missing") or "tabela de preços ausente em meta (metrics.price_table)")}</p>')

    def cost_text(e) -> str:
        cost = _fmt_cost(e.get("cost"))
        if e.get("cost") is not None and est.get("currency"):
            cost += " " + str(est.get("currency"))
        return _esc(cost)

    card_rows = ""
    for cid, e in (est.get("by_card") or {}).items():
        t = e.get("tokens") or {}
        card_rows += (
            f'<tr><td>{_esc(cid)}</td><td>{_esc(e.get("title") or DASH)}</td>'
            f'<td>{_esc(e.get("assignee") or DASH)}</td>'
            f'<td class="num">{_esc(e.get("calls", 0))}</td>'
            f'<td class="num">{_fmt_html(t.get("input"))}</td><td class="num">{_fmt_html(t.get("output"))}</td>'
            f'<td class="num">{_fmt_html(t.get("cache_read"))}</td><td class="num">{_fmt_html(t.get("cache_write"))}</td>'
            f'<td class="num">{cost_text(e)}</td></tr>')
    if not card_rows:
        card_rows = "<tr>" + "".join(f"<td>{DASH}</td>" for _ in range(9)) + "</tr>"
    member_rows = ""
    for agent, e in (est.get("by_member") or {}).items():
        t = e.get("tokens") or {}
        member_rows += (
            f'<tr><td>{_esc(agent)}</td><td class="num">{_esc(e.get("calls", 0))}</td>'
            f'<td class="num">{_fmt_html(t.get("input"))}</td><td class="num">{_fmt_html(t.get("output"))}</td>'
            f'<td class="num">{_fmt_html(t.get("cache_read"))}</td><td class="num">{_fmt_html(t.get("cache_write"))}</td>'
            f'<td class="num">{cost_text(e)}</td></tr>')
    if not member_rows:
        member_rows = "<tr>" + "".join(f"<td>{DASH}</td>" for _ in range(7)) + "</tr>"

    notes: list = []
    if est.get("runs_missing"):
        notes.append(f'<li>{DASH} {_esc(est["runs_missing"])}</li>')
    if est.get("card_missing"):
        notes.append(f'<li>{DASH} {_esc(est["card_missing"])}</li>')
    if not est.get("table_missing"):
        for cid, e in (est.get("by_card") or {}).items():
            if e.get("missing"):
                notes.append(f'<li>Card {_esc(cid)} sem custo: {DASH} {_esc(e["missing"])}</li>')
        for agent, e in (est.get("by_member") or {}).items():
            if e.get("missing"):
                notes.append(f'<li>Membro {_esc(agent)} sem custo: {DASH} {_esc(e["missing"])}</li>')
    un = est.get("unattributed")
    if un:
        notes.append(f'<li>Execuções sem card_id (não atribuídas por card): chamadas={_esc(un.get("calls"))}, '
                     f'tokens={_fmt_html(un.get("total_tokens"))}, custo estimado={_esc(_fmt_cost(un.get("cost")))}'
                     + (f' · {DASH} {_esc(un.get("missing"))}' if un.get("missing") else '') + '</li>')
    total = _fmt_cost(est.get("total_cost"))
    if est.get("total_cost") is not None and est.get("currency"):
        total += " " + str(est.get("currency"))
    table_note = f" (estimado; tabela de {_esc(est.get('table_date'))})" if est.get("table_date") else ""
    total_item = f'<li><span>Total estimado{table_note}</span><strong class="num">{_esc(total)}</strong></li>'
    if est.get("total_missing"):
        notes.append(f'<li>{DASH} {_esc(est["total_missing"])}</li>')
    notes_html = f'<ul class="notes">{"".join(notes)}</ul>' if notes else ""
    return f"""{header}
    <ul class="metrics">{total_item}</ul>
    <h3>Custo estimado por card</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Card</th><th>Título</th><th>Responsável</th><th class="num">chamadas</th>
          <th class="num">entrada</th><th class="num">saída</th><th class="num">cache leitura</th>
          <th class="num">cache escrita</th><th class="num">Custo estimado</th></tr></thead>
        <tbody>{card_rows}</tbody>
      </table>
    </div>
    <h3>Custo estimado por membro</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Membro</th><th class="num">chamadas</th><th class="num">entrada</th>
          <th class="num">saída</th><th class="num">cache leitura</th><th class="num">cache escrita</th>
          <th class="num">Custo estimado</th></tr></thead>
        <tbody>{member_rows}</tbody>
      </table>
    </div>{notes_html}"""


def render_html(data: dict) -> str:
    """Self-contained HTML5 page in pt-BR with the same sections as render_markdown."""
    d = data["demand"]
    title = _esc(d["title"] if d["title"] is not None else DASH)
    phases = data["phase_durations_s"] or {}
    if phases:
        phase_rows = "".join(
            f"<tr><td>{_label(PHASE_LABELS, k)}</td><td class=\"num\">{_fmt_html(v)}</td></tr>"
            for k, v in phases.items())
    else:
        phase_rows = f"<tr><td>{DASH}</td><td class=\"num\">{DASH}</td></tr>"

    claims = data["claims"] or {}
    if claims:
        claim_rows = "".join(
            f"<tr><td>{_esc(agent)}</td>" + "".join(
                f"<td class=\"num\">{_esc(v.get(key, 0))}</td>" for key, _ in CLAIM_CATEGORIES) + "</tr>"
            for agent, v in claims.items())
    else:
        claim_rows = "<tr>" + "".join(f"<td>{DASH}</td>" for _ in range(1 + len(CLAIM_CATEGORIES))) + "</tr>"

    tokens = data["tokens"] or {}
    if tokens:
        token_rows = "".join(
            f"<tr><td>{_esc(agent)}</td><td class=\"num\">{_fmt_html(t['calls'])}</td>"
            f"<td class=\"num\">{_fmt_html(t['input'])}</td><td class=\"num\">{_fmt_html(t['output'])}</td>"
            f"<td class=\"num\">{_fmt_html(t['cache_read'])}</td><td class=\"num\">{_fmt_html(t['cache_write'])}</td></tr>"
            for agent, t in tokens.items())
    else:
        token_rows = "<tr>" + "".join(f"<td>{DASH}</td>" for _ in range(6)) + "</tr>"

    claim_heads = "".join(f"<th class=\"num\">{label}</th>" for _, label in CLAIM_CATEGORIES)
    metrics = [
        ("Tempo de espera humana nos portões (s)", _fmt_html(data.get("human_wait_s"))),
        ("Ciclos dev ↔ QA", _fmt_html(data.get("dev_qa_loops"))),
        ("Retornos de segurança", _fmt_html(data.get("security_returns"))),
        ("Rendimento de primeira passagem em QA", _fmt_html(data.get("fpy"))),
        ("Falhas operacionais (queda/limite/tempo esgotado)", _fmt_html(data.get("operational_failures"))),
        ("Falhas de qualidade (retrabalho)", _fmt_html(data.get("quality_failures"))),
        ("Decisões em nome do operador", _fmt_html(data.get("by_proxy_decisions"))),
    ]
    metric_items = "".join(
        f"<li><span>{label}</span><strong class=\"num\">{value}</strong></li>" for label, value in metrics)

    learning = data.get("learning") or {}
    learning_html = ""
    for key, label, _ in LEARNING_SECTIONS:
        items = learning.get(key) or []
        entries = "".join(f"<li>{_esc(item)}</li>" for item in items) if items else f"<li>{DASH}</li>"
        learning_html += f"<h3>{_esc(label)}</h3><ul class=\"notes\">{entries}</ul>"

    metrics_html = _metrics_sections_html(data.get("metrics") or {})
    funnel_html = _flow_funnel_html(data.get("flow_funnel") or {})
    estimated_cost_html = _estimated_cost_html(data.get("estimated_cost") or {})

    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Relatório do ciclo — {title}</title>
<style>
  :root {{
    --bg: var(--background, #0f1115);
    --fg: var(--foreground, #e6e8ee);
    --muted: var(--muted-foreground, #8b93a7);
    --link: var(--accent, #7c9cff);
    --line: var(--border, #2a2f3a);
    --panel: var(--card, #171a21);
    --panel2: color-mix(in srgb, var(--fg) 6%, var(--panel));
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--fg);
    font: 14px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }}
  .page {{ max-width: 960px; margin: 0 auto; padding: 24px 20px 48px; display: grid; gap: 16px; }}
  .card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 16px 18px; }}
  h1 {{ margin: 0 0 10px; font-size: 21px; line-height: 1.3; overflow-wrap: anywhere; }}
  h2 {{ margin: 0 0 12px; font-size: 13px; text-transform: uppercase; letter-spacing: .8px; color: var(--muted); }}
  h3 {{ margin: 18px 0 8px; font-size: 13px; color: var(--muted); }}
  .meta {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px 18px; margin: 0; }}
  .meta div {{ min-width: 0; }}
  .meta dt {{ font-size: 11px; text-transform: uppercase; letter-spacing: .6px; color: var(--muted); }}
  .meta dd {{ margin: 2px 0 0; overflow-wrap: anywhere; }}
  .meta .status {{ color: var(--link); }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }}
  th {{ color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .5px; font-weight: 600; }}
  tbody tr:last-child td {{ border-bottom: 0; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .metrics {{ list-style: none; margin: 0; padding: 0; display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 8px 16px; }}
  .metrics li {{ display: flex; justify-content: space-between; gap: 12px;
    padding: 7px 10px; background: var(--panel2); border: 1px solid var(--line); border-radius: 8px; }}
  .metrics span {{ color: var(--muted); }}
  .notes {{ margin: 0; padding-left: 20px; color: var(--muted); display: grid; gap: 6px; }}
  .missing {{ color: var(--muted); font-size: 11px; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }}
  .badge-ok {{ background: color-mix(in srgb, #22c55e 15%, transparent); color: #22c55e; }}
  .badge-warn {{ background: color-mix(in srgb, #f59e0b 15%, transparent); color: #f59e0b; }}
  .badge-bad {{ background: color-mix(in srgb, #ef4444 15%, transparent); color: #ef4444; }}
  .badge-neutral {{ background: color-mix(in srgb, var(--muted) 15%, transparent); color: var(--muted); }}
  @media (max-width: 640px) {{
    .page {{ padding: 14px 12px 32px; }}
    .card {{ padding: 13px 12px; }}
    h1 {{ font-size: 18px; }}
  }}
</style>
</head>
<body>
<main class="page">
  <header class="card">
    <h1>Relatório do ciclo — {title}</h1>
    <dl class="meta">
      <div><dt>Título</dt><dd>{title}</dd></div>
      <div><dt>ID</dt><dd>{_esc(d["id"])}</dd></div>
      <div><dt>Trilha</dt><dd>{_label(TRACK_LABELS, d["track"])}</dd></div>
      <div><dt>Status</dt><dd class="status">{_label(STATUS_LABELS, d["status"])}</dd></div>
    </dl>
  </header>
  <section class="card">
    <h2>Fluxo</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Fase</th><th class="num">Segundos</th></tr></thead>
        <tbody>{phase_rows}</tbody>
      </table>
    </div>
    <h3>Métricas</h3>
    <ul class="metrics">{metric_items}</ul>{funnel_html}
  </section>
{metrics_html}
  <section class="card">
    <h2>Afirmações verificadas</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Agente</th>{claim_heads}</tr></thead>
        <tbody>{claim_rows}</tbody>
      </table>
    </div>
  </section>
  <section class="card">
    <h2>Tokens</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Agente</th><th class="num">chamadas</th><th class="num">entrada</th>
          <th class="num">saída</th><th class="num">leitura de cache</th><th class="num">escrita de cache</th></tr></thead>
        <tbody>{token_rows}</tbody>
      </table>
    </div>
  </section>
  <section class="card">
    <h2>Custo estimado (estimado)</h2>
    {estimated_cost_html}
  </section>
  <section class="card">
    <h2>Oportunidades de aprendizado</h2>
    {learning_html}
  </section>
  <section class="card">
    <h2>Metodologia e limitações</h2>
    <ul class="notes">
      <li>Todos os números acima são calculados por código a partir do banco do Now U See Me; nenhum modelo estima números.</li>
      <li><code>—</code> significa sem dados, não zero.</li>
      <li>As afirmações verificadas cobrem apenas declarações que os agentes registraram; declarações não registradas não são medidas.</li>
      <li>Métricas de produção (deploys, incidentes) estão fora do alcance do kit: o fluxo termina em pronta para merge.</li>
      <li>Métricas novas usam apenas o banco (zero estimativa de modelo); <code>—</code> nomeia a instrumentação ausente.</li>
      <li>Faixas de expectativa são calibráveis em <code>meta</code>; demandas <code>is_kit_cycle</code> e denylist ficam fora dos agregados.</li>
    </ul>
  </section>
</main>
</body>
</html>
"""
