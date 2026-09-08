---
name: isa-agent
description: >-
  Domain knowledge for Belcorp's ISA AI agent in UnifyApps (id e_675d12a3811a3c4a299aff46):
  system instructions, Tasks/topics, Global and task-scoped Tools with activation descriptions,
  routing/escalation rules, and production-safe edit workflows. Use when working with ISA,
  Belcorp consultora assistant, ÉSIKA/Cyzone/Lbel agent prompts, SetTopic/SwitchTopic,
  CDR/reclamos, product queries, add-to-cart CUV, or any ISA task/tool change in UnifyApps UAT.
---

# ISA Agent (UnifyApps)

Snapshot of production ISA knowledge for Cursor agents. Tenant: **Belcorp UAT**.

| Field | Value |
|---|---|
| Agent id | `e_675d12a3811a3c4a299aff46` |
| Name | ISA |
| Role | Mentora digital, consultora líder, aliada de negocio. |
| Goal | Acompañar, motivar y guiar a las consultoras para que vendan más, usen sus herramientas digitales y crezcan en el negocio. |
| Entity version | 36582 |
| Snapshot | 2026-07-22T21:46:34.647806+00:00 |
| Tasks | 34 (15 enabled) |
| Global tools | 20 |

## When to use this skill

- Inspecting or editing ISA system / task instructions
- Understanding which tool/topic handles a consultora intent
- Adding/removing automations as ISA tools
- Debugging routing (SetTopic / SwitchTopic / Fallback / Atención al Cliente)
- Anything mentioning ISA, CDR/reclamos, CUV/add-to-cart, product PREDT tools

Pair with the **unifyapps** skill for MCP mechanics (save/deploy/version). This skill is the **content** of ISA.

## Hierarchy

```
ISA  e_675d12a3811a3c4a299aff46
├── system instructions     → agent-instructions.md
├── Global Tools (20)       → global-tools.md
└── Tasks / topics (34)     → topics-index.md → topics/*.md
```

## Production safety

ISA serves thousands of daily interactions across ~16 markets.

- **Reads** (`get_agent`, `get_topic`, `list_tools`, …) are always safe.
- **Writes** (`save_agent_instructions`, `save_task_instructions`, `add_automation_as_tool`,
  `remove_task_tool`, `deploy_agent`, `deploy_automation`) require **explicit user confirmation**.
- Prefer a test agent/topic when experimenting.
- Before `save_task_instructions`, always `list_task_tools` and pass the full `tool_ids` list —
  an empty/partial list **deletes** tools.

## Quick routing map (enabled production tasks)

- **Add to Cart** (`e_697c8862a323462f83bdd3fa`) — 2 tools → [add-to-cart--83bdd3fa.md](topics/add-to-cart--83bdd3fa.md)
- **Atencion al Cliente** (`e_6838f0195ec8d33ac28a6653`) — 1 tools → [atencion-al-cliente--c28a6653.md](topics/atencion-al-cliente--c28a6653.md)
- **Cuenta de Usuario** (`e_683950415ec8d33ac28a6676`) — 6 tools → [cuenta-de-usuario--c28a6676.md](topics/cuenta-de-usuario--c28a6676.md)
- **Documentos y Links** (`e_6839515c5ec8d33ac28a667b`) — 8 tools → [documentos-y-links--c28a667b.md](topics/documentos-y-links--c28a667b.md)
- **Entrenamiento** (`e_6838f1135ec8d33ac28a6655`) — 4 tools → [entrenamiento--c28a6655.md](topics/entrenamiento--c28a6655.md)
- **Informacion Financiera** (`e_683952605ec8d33ac28a667e`) — 7 tools → [informacion-financiera--c28a667e.md](topics/informacion-financiera--c28a667e.md)
- **Mensajes_No_Deseados** (`e_6840860967fd2e04f381b8fa`) — 16 tools → [mensajes-no-deseados--f381b8fa.md](topics/mensajes-no-deseados--f381b8fa.md)
- **Menus Dinamicos** (`e_68394b385ec8d33ac28a665a`) — 2 tools → [menus-dinamicos--c28a665a.md](topics/menus-dinamicos--c28a665a.md)
- **Preguntas Generales** (`e_68394c3dbae82d1f0a9bee8f`) — 4 tools → [preguntas-generales--0a9bee8f.md](topics/preguntas-generales--0a9bee8f.md)
- **Reclamos (CDR) – Task** (`e_691b9a2927152876b104884d`) — 8 tools → [reclamos-cdr-task--b104884d.md](topics/reclamos-cdr-task--b104884d.md)
- **Relacionado a Incentivos** (`e_68394d7f5ec8d33ac28a6666`) — 5 tools → [relacionado-a-incentivos--c28a6666.md](topics/relacionado-a-incentivos--c28a6666.md)
- **Relacionado a Pedidos** (`e_683953eabae82d1f0a9bee9e`) — 9 tools → [relacionado-a-pedidos--0a9bee9e.md](topics/relacionado-a-pedidos--0a9bee9e.md)
- **Relacionado a Productos** (`e_683955255ec8d33ac28a668d`) — 7 tools → [relacionado-a-productos--c28a668d.md](topics/relacionado-a-productos--c28a668d.md)
- **Relacionado a Registro** (`e_68394ee25ec8d33ac28a666e`) — 5 tools → [relacionado-a-registro--c28a666e.md](topics/relacionado-a-registro--c28a666e.md)
- **Small Talk** (`e_68394e045ec8d33ac28a6668`) — 1 tools → [small-talk--c28a6668.md](topics/small-talk--c28a6668.md)

Disabled / experimental tasks (CDI copies, WIP): Atención al Cliente CDI, cambios y devoluciones, Carousal , Cuenta de Usuario CDI, Documentos y Links CDI, Entrenamiento CDI, Información Financiera CDI, Knowledge Product Info, medios de pago, Menu Dinamico CDI, Preguntas Generales CDI, Product Info Agentic, Relacionado a Incentivos CDI, Relacionado a Pedidos CDI, Relacionado a Productos CDI, Relacionado a Registro CDI, Returns and Changes, Returns and Changes, Small Talk CDI.
Full table: [topics-index.md](topics-index.md).

## Key global tools (see global-tools.md for full descriptions)

- `Belcorp | Answer_product_query` — product Q&A / recommendations (not PREDT specialty cases)
- `Belcorp | Add to cart` — CUV codes → cart
- `Belcorp | Medios de pago` / `Belcorp | Cambios y devoluciones` — payments & returns info
- `Fallback (Herramienta no encontrada)` — no matching tool after Clarify
- `Belcorp | STSaludo` — short greetings without clear intent
- PREDT specialty: Perfume Larga Duración Hombre, Perfume Delicado, Perfume Fuerte, Punta Delineador, Base Piel Grasa
- `MTO`, Homme Expert, Regalables / Poniendo (campaign training)

## System-instruction priorities (summary)

Full text: [agent-instructions.md](agent-instructions.md).

1. Security & compliance
2. Mandatory tool validations
3. Business / operational restrictions
4. Contingency handling
5. Conversational style

Critical behaviors:
- Use **SetTopic** only if present in current `tools`; else **SwitchTopic**; else Fallback.
- Escalate to topic **"Atención al Cliente"** on human/agent requests or after ~3 frustrated loops.
- Product answers must call product tools — never invent prices/catalog; pair product replies with images.
- Documents/links → **ReferFromKnowledge** (or task tools), never free-form Final_Answer for files.
- Images: only Add to Cart on valid 5-digit CUV with `Cód./CUV` label.

## How to refresh this snapshot

From the UnifyApps repo root:

```bash
python .cursor/skills/isa-agent/scripts/dump_isa.py
python .cursor/skills/isa-agent/scripts/package_isa.py
```

Or via MCP: `get_agent` + lookup topics for `properties.aiAgentId` + `list_tools` per topic.

## Reference files

- [agent-instructions.md](agent-instructions.md) — full system prompt
- [global-tools.md](global-tools.md) — all GLOBAL tools + descriptions
- [topics-index.md](topics-index.md) — all tasks
- [topics/](topics/) — per-task instructions + tools
- `_raw_dump.json` — machine-readable snapshot (do not edit by hand)
