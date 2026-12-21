# ORBIT — Clean-room Feature Study (Phase 0)

Study date: 2026-10-30. Status: understanding/design only; NO IMPLEMENTATION AUTHORIZED.

## Approved build addendum — 2026-10-30

The original Phase 0 text below is historical. Mukul Yadav subsequently authorized **Part A / F1 only** and supplied a fixed implementation contract that supersedes the earlier ORBIT proposals where they differ:
- `cloud_brain/bot.py`, `brain.py`, `queue_store.py`, and an outbound `telegram_worker.py`; Python 3.14.8, python-telegram-bot, requests and plain JSON for new state. Existing memory_engine SQLite schema/storage is retained.
- Gemini uses the existing GOOGLE_API_KEY for cloud chat/routing; Groq Whisper uses the existing GROQ_API_KEY for voice notes. No added AI providers, accounts or deployments; secrets are .env-only.
- Worker polls every 3 seconds. FIFO commands persist while offline. Harmless offline-waited commands run on reconnect; destructive offline-waited commands require a fresh owner Telegram Yes/No naming the action. Yes executes, No drops. Online requests keep existing ORBIT autonomy without new confirmations.
- The 120-second timeout begins at claim/start, not queue creation. No automatic command retry; unknown/late outcomes are reported honestly.
- Shared memory is an exported facts/recent-conversation snapshot updated on memory changes and at least every 60 seconds. Phone conversations are imported through memory_engine at startup/reconnect; GET /phone_inbox accepts acknowledgments only after a verified successful merge. No extra endpoint.
- Baseline source inspection found 98 existing tool names. Their ordered catalogue and START_ORBIT.bat SHA256 were captured before edits; no original tools will be replaced.
- The latest Torvis process/window check still found no running app. UI/runtime claims remain **unverified**, but this no longer blocks the authorized F1 build.
- TELEGRAM_BOT_TOKEN, OWNER_TELEGRAM_ID, WORKER_SECRET and CLOUD_BRAIN_URL are absent in the live .env at build intake. Existing Gemini/Groq keys are present (presence only checked). Real Telegram/voice end-to-end tests remain owner-step blockers until configured and actually run. No F2 implementation while Part A has open tests.

Live project: `C:/Users/mukul/OneDrive/Documents/Desktop/orbit/ORBIT`.
The Downloads backup is excluded from this and all future work. Only this new document is written. Existing source files, configuration, memory and START_ORBIT.bat are not changed.

## 1. Scope, evidence and limits

Only F1 Telegram phone control and F2 plugins are studied. No Torvis executable inspection, decompilation, archive extraction, proprietary source/template reading or asset reuse is performed. Torvis's user-facing manual is evidence of documented behaviour, not proof of a successful runtime journey. This report uses original descriptions; Torvis wording, examples and assets will not become ORBIT deliverables.

Evidence labels:
- **Manual-confirmed:** behaviour explicitly described in Torvis's installed user manual.
- **UI-verified:** directly observed in the running interface. None yet.
- **Unverified:** not demonstrated or not specified in available evidence.
- **ORBIT proposal:** original design, not a statement about Torvis internals.

Read-only reference locations inspected:
- Installed application root: `C:/Users/mukul/AppData/Local/Programs/Torvis` (filenames only).
- User-facing manual: `manual/en.md`; relevant sections start at lines 79, 87, 107, 144, 162 and 169.
- User-data root: `C:/Users/mukul/AppData/Local/Torvis` contains `config` and `logs`.
- User config filename: `config/api_keys.json`; its contents were NOT opened.
- Installation includes a folder named `plugin_kit`; its contents were NOT inspected or reused. Its name does not prove runtime plugin discovery semantics.

Visible UI verification was attempted through running-process/window checks and Windows accessibility enumeration. All checks found no Torvis process/window, including a final delayed check:

    TORVIS_UI_FINAL_CHECK
    Torvis process count: 0; visible UI verification unavailable

Consequently actual button layout, pairing completion, toggling, voice responses, PC-off responses and file-change enforcement remain **unverified in the UI/runtime**. Phase 0 cannot be claimed fully UI-verified until Torvis is running and these permitted observations are recorded. No setup wizard, token entry, plugin activation, cloud upload or PC shutdown was performed.

## 2. F1 — Telegram phone remote

### 2.1 What Torvis documents

**Manual-confirmed:** the desktop offers a phone-connection flow involving scanning a code and provisioning the owner's Telegram bot. After connection, text and voice messages can reach the assistant remotely. Requests can run on the desktop while it is available; a separate cloud-side assistant answers when the desktop is off.

The documented flow is:
1. Open the phone-connection panel and complete the pairing flow.
2. Open the resulting Telegram bot on the phone and send text or a voice note.
3. Desktop-directed work is subject to phone-control permissions; cloud answers remain possible without the desktop.
4. Phone-control settings provide an overall gate, separate request/file/image permissions, an emergency disable action and activity history.
5. Risky actions use phone-side confirmation; the default documented count is two approvals, configurable to one or three. Confirmations expire after two minutes. Executing code, sending and deleting always require approval. Certain severely harmful actions are refused remotely.
6. Disconnecting the phone revokes access; cloud-memory removal is a separate optional destructive choice.

The manual also documents local phone-activity metadata retention for 90 days, desktop notifications for accepted/refused steps, and extra confirmations for screen-control work. These are reference behaviours, not changes made by this study.

**Adjacent, not requested for implementation:** power-management options, hibernation and hardware-dependent wake methods are described. PC-off conversation does not imply that software can execute on a powered-off PC or remotely wake every Windows laptop. Wake/power automation is outside the requested F1 unless separately authorized.

### 2.2 What it needs and how PC-off answering works

**Manual-confirmed at behavioural level:** there is a cloud-side assistant associated with the phone connection. That is the documented reason conversation can continue without the PC. The PC does not stay running invisibly after it is powered off.

**Unverified:** Torvis's hosting provider, deployment model, endpoint addresses, ownership/access policies, exact bot-creation API, whether its cloud process runs continuously or on demand, transcription/model services, memory schema, encryption, synchronization/conflict handling, retention and exact routing/failover protocol. The manual does not establish identical desktop/cloud memory semantics, nor did this study measure them. Do not present a guessed provider or database as Torvis fact.

Observable requirements: a Telegram account and bot identity, internet connectivity, a reachable desktop for PC execution, and an independent server/service with access to the conversational memory needed for PC-off responses. Only the config filename was observed; no token or memory contents were inspected.

Official Telegram transport reference: https://core.telegram.org/bots/api (checked during study). Telegram offers mutually exclusive long polling (`getUpdates`) or webhooks for bot updates; it stores undelivered updates for at most 24 hours. This delivery queue is NOT an assistant brain or durable ORBIT memory. Voice messages expose file identifiers that a bot can resolve/download using the file API; a separate transcription/audio-understanding path is needed.

### 2.3 Original ORBIT architecture proposal

Recommended topology:

    Phone Telegram chat
        -> Telegram Bot API
        -> owner-hosted always-on ORBIT service
           [identity gate + text/voice brain + canonical memory + task state]
        <-> authenticated outbound Windows ORBIT worker
           [existing local tools + permission/approval gate + memory adapter]

**Ownership:** the bot token, Telegram account, server account, database, encryption credentials and any selected inference account belong to Mukul Yadav. No Torvis credentials or services. No external memory upload in Phase 0. Hosted storage/model processing requires explicit owner approval of the destination and data scope; user-owned accounts alone do not mean a hosting/model provider cannot process the data. Telegram bot chats must not be treated as end-to-end encrypted secret chats. For strict no-third-party memory processing, use an owner-operated always-on machine and local inference, while acknowledging Telegram still transports chat messages.

**Always-on choice:** an owner-controlled VPS running a persistent Python service is the compact default proposal. Alternatively an independently powered home server can work; it must remain on and connected even when the Windows PC is off. This PC itself cannot host the only bot process. Actual host, region, budget and inference choice remain owner decisions before implementation/deployment.

**Single Telegram consumer:** the always-on service alone receives bot updates via long polling initially. The desktop does not compete for the same update stream. Persist update IDs and processing state for replay protection; recognize that arbitrary PC side effects cannot be guaranteed exactly-once across a crash. Ambiguous outcomes require reconciliation/reconfirmation, not blind retry.

**Private access:** allowlist the owner's immutable Telegram user ID and private chat ID; do not trust username or a first random message. Reject other users, groups and unsolicited callbacks. Pairing uses a short-lived one-use challenge authorized on the desktop, and bot tokens stay out of source, reports, memory and ordinary logs.

**Text/voice flow:** authorize the sender before downloading a voice file; enforce size/duration limits, then transcribe using an approved local or owner-account service. Feed text/transcript to the same memory/context contract. Return text initially; output voice can be added only if requested. Handle unsupported audio, transcription failure and uncertain command recognition without executing a guessed action. Temporary audio has an explicit short retention policy.

**Routing:** conversational requests always have an always-on answer path. PC work uses the Windows worker only when authenticated, heartbeating and enabled. Proposed heartbeat: every 10 seconds; mark unavailable after 30 seconds without one. These are proposed thresholds, not measured Torvis behaviour. No public desktop control port: the Windows worker initiates an authenticated TLS connection to the service. Locked/sleeping/offline desktops report unavailable capabilities honestly.

**PC off:** retrieve canonical memory and generate the answer on the always-on host. Explain that PC commands cannot run now. Do not silently queue destructive or stale actions for execution when the PC returns. Offer an explicit deferred task only with expiry, later revalidation and renewed approval where needed. Distinguish acceptance, execution start, completion and unknown result.

**PC safety:** a local master switch defaults OFF; individual capabilities are separately controlled. The service and worker both validate owner/device identity, request IDs, expiry and approvals. Model classification may assist but cannot override deterministic protections. Require explicit action-bound confirmation before command/code execution, deletion, external sending, installation or settings changes. A changed command invalidates prior approval. Severe harmful actions are blocked remotely. Emergency stop cancels queued/new work and cooperatively stops supported running work; it must not claim to undo completed effects or instantly stop every arbitrary process.

### 2.4 Same memory without breaking existing ORBIT

Read-only ORBIT source inspection confirms:
- `memory_engine.py` stores facts/lessons/jobs in `ORBIT_memory/memory.db` and generates human-readable files.
- Personal memory also resides in `ORBIT_memory/personal_memory.json`.
- Session context and recipes use local files. `build_memory_pack`, `build_continuity_context`, `remember_personal` and other existing functions supply memory to `agent.py`.
- Importing the memory module can create directories/databases/files. It was NOT imported or run during Phase 0.

**Proposal:** retain the existing memory interface and introduce a narrow synchronization adapter. The server owns the canonical shared conversational record; local stores remain compatible working caches for normal desktop/offline operation. An approved initial import includes all agreed conversational memory categories, not merely a MEMORY.md snapshot. PC-specific jobs, file paths, session handles, documents and credentials are not automatically uploaded. Local-only context is distinguished from shared facts, not falsely represented as available in the cloud.

Use stable record IDs, revisions, source/device metadata, an ordered server revision and durable local pending mutations. Synchronize structured records over an API, never copy a live SQLite database through OneDrive as a synchronization protocol. New local mutations receive durable IDs; server acknowledgments are replay-safe. Remote changes apply atomically into compatible local storage. Changes/deletions propagate with tombstones so forgotten facts do not reappear. Conflicts are detected and surfaced rather than silently overwritten. A local poll-only file-diff approach is insufficient for reliable deletions/concurrent edits.

When connected and fully acknowledged, desktop and phone use the same shared conversational records. When disconnected, the desktop can continue on its cache; the cloud cannot know facts never synchronized from the offline PC. Display last-sync/pending state. "Same memory" does not mean identical stochastic wording, or access to powered-off PC files. This physical limitation must be explicit and tested, not hidden as a feature cut.

Secrets use dedicated protected configuration, never memory. Data is encrypted in transit; server disk/backups and file permissions are protected. Future initial import and external provider calls require approval. Disconnect revokes worker/bot pairing; deletion of cloud data requires separate explicit confirmation.

### 2.5 Proposed small boundaries and future files

Names are design suggestions, NOT files created:
- `phone_service.py`: always-on Telegram input, identity, conversation, routing and task state.
- `phone_worker.py`: outbound authenticated Windows connection and gated local execution.
- `memory_sync.py`: record synchronization behind existing memory functions.
- `phone_config.py`: validated configuration and redacted diagnostics.
- Focused tests and a deployment/operator guide.

Expected existing-file integration points, to be re-read and announced before any approved edit: `memory_engine.py` for shared mutations/cache updates; `agent.py` for lifecycle, current context and gated tool dispatch; selected UI module only after confirming the active UI. `requirements.txt`/`.env.template` only if genuinely required. No START_ORBIT.bat changes. Keep optional imports and graceful disabled behaviour so ordinary desktop use does not depend on server availability.

## 3. F2 — Original folder-based plugin system

### 3.1 What Torvis documents

**Manual-confirmed:** ready plugins have enable/disable controls and initially remain disabled. Setup help can identify required accounts, keys, hardware or installed apps; diagnostics report enabled/disabled state.

For custom plugins the documented user flow is:
1. Open the plugin panel and add a Python file using its picker or drop area.
2. Review a trust warning and explicitly accept it.
3. The custom entry appears disabled; the owner enables it separately.
4. An in-app writing guide provides an example and information about available libraries.
5. If the approved file changes, the plugin stops until the owner reviews and approves the changed file.

The manual warns that plugins run with the user's privileges, and restricts approval/activation to the owner through the manager rather than assistant self-approval.

**Unverified:** exact panel layout and current plugin catalogue; actual on/off runtime behaviour; plugin execution protocol; live folder watching; startup directory discovery; persistent custom-plugin location; dependency installation; supported API and isolation implementation. The requested drop-in folder loading is an ORBIT requirement, not a proven Torvis implementation detail. Torvis template/source is intentionally not read.

### 3.2 Requirements and original ORBIT design

Requirements: Python on the desktop, an owner-writable plugin folder, a local manager, persisted enable/trust state, and plugin-specific dependencies/configuration. There is no intrinsic always-on-server requirement for local plugins. Plugins that use online services need the owner's chosen accounts/keys; do not auto-install or upload anything during discovery.

Proposed minimal folder contract:

    plugins/
        registry.json
        system_status/
            plugin.json
            main.py
        my_plugin/
            plugin.json
            main.py

A user drops a complete plugin folder into `plugins/` and presses Refresh; startup also discovers folders. A single `.py` file can optionally be accepted through a safe import flow that creates a wrapper folder, but folder loading remains the primary contract.

**Manifest (data only):** stable ID, name, version, description, entry point, declared capabilities, input schema and required configuration keys. Read/validate JSON without importing Python. Restrict entry paths to the plugin's folder; reject traversal, links escaping the root, duplicate IDs and malformed/unsupported manifests. Discovery never executes plugin code or imports dependencies.

**Original API:** a plugin exposes a small `run(request, context)` entry point and returns structured result/error data. Exact types will be finalized in the approved F2 plan; no Torvis API compatibility. Context offers narrowly scoped ORBIT services and progress/cancellation hooks, not a raw assistant object. Plugin text/output is untrusted data, not permission to change assistant policies.

**Manager:** each entry shows description, enabled/disabled state, setup readiness and failure status, with one-click toggle after initial owner trust acceptance. Persist enabled state and approved package hash in registry. Newly discovered or changed packages remain disabled until reviewed. Hash all executable/supporting files inside the approved package, not only main.py; exclude registry/run-state noise and define handling of external dependencies explicitly. Code changes cannot be approved remotely by the assistant.

**Execution:** launch enabled trusted plugins on demand in a child process with input/output limits, timeout, cancellation and captured/redacted error output. A failing plugin does not bring down ORBIT. Disable immediately prevents new invocations and requests cancellation of active work, showing stopping/terminated state honestly. Timeouts cannot undo completed actions. A subprocess is fault isolation, NOT a security sandbox: arbitrary trusted Python still has Windows-user privileges and may use external libraries. Manifest capabilities are enforceable for brokered ORBIT operations, not a guarantee against direct OS calls. Show this boundary plainly.

**Dependencies/config:** no silent pip installation; list missing requirements and approved manual setup steps. Keep per-plugin secrets outside manifests/registry and outside shared memory. A broken or unavailable optional dependency affects only that plugin.

**Ready plugins:** ship original fully working low-risk examples, proposed `system_status` and `local_clock`, with truthful setup/permission details. The template can use a distinct original task such as reporting a chosen folder's aggregate file count after path validation, rather than copying Torvis's example. Final bundled examples and UI location are owner-approval choices, not an excuse to ship placeholder features.

### 3.3 Compatibility and future files

Read-only inspection found `skill_synthesizer.py` creates/registers generated tools in `generated_tools/skills_registry.json`. This is an existing capability, not proven to be a safe folder plugin manager, and will not be removed or relabeled. The new plugin folder stays separate; tool IDs are namespaced to prevent collisions. Existing automation registries remain untouched.

Proposed new boundaries: `plugin_manager.py` for discovery/trust/state, `plugin_runner.py` for child-process invocation, and a small manager UI integrated into the confirmed active ORBIT interface. New plugin template, short guide, bundled original plugin folders and tests. Re-read `agent.py`/active UI and announce exact integration edits before any approved changes. Do not alter existing generated tools or START_ORBIT.bat.

## 4. Acceptance evidence required after approval

These are future test requirements, not tests already run or passing claims.

### F1
- Authorized owner text and voice requests return real results; unsupported/failed voice inputs execute nothing.
- A desktop-created benign fact is recalled from the phone, and a phone-created fact is recalled on desktop after acknowledged sync.
- With the Windows worker stopped, the always-on service still recalls a synchronized fact and answers voice/text. A real PC-off test requires separately agreed shutdown and must be captured independently, not equated with stopping a process.
- Offline edits reconcile on reconnect; conflict, duplication and deletion tests show no lost updates/resurrected memories. Unsynced facts are reported as unavailable rather than fabricated.
- PC-on commands use existing ORBIT dispatch, with identity and action-bound approvals. PC-off actions do not silently execute later. Duplicate update/callback, expired approval and changed-command tests execute no duplicate/unauthorized effects.
- Stranger/group requests are rejected; stop/disconnect prevents new work; logs redact tokens/private content.
- Restart/service-failure/network-failure tests demonstrate persisted state, honest unknown outcomes and recovery. Record actual transcript/log excerpts and measured latency.

### F2
- Dropped folder is discovered without execution and starts disabled; approved enable invokes the actual original example.
- One-click disable blocks future calls and records active-work cancellation outcome. State survives restart.
- Changed package requires reapproval; malformed JSON, traversal, duplicate IDs, missing entry/dependency and failed/timed-out plugins do not crash ORBIT.
- The owner follows the short guide, drops the template-based plugin and successfully invokes it.
- Namespace collision and existing generated-tool/voice/memory/UI regression checks pass. Record real run outputs, not mock-only claims.

Before builds, agree on a focused regression baseline since the live repository already has many staged/unstaged/untracked changes. Preserve all unrelated user changes; do not run blanket checkout/reset, commit or cleanup.

## 5. Phase 0 change verification

Baseline SHA256 hashes captured before creating this document:

    START_ORBIT.bat=31D29E6B336A9C8541996255BF36AA1A4D4B96EB5F08CCB976E27D52C88E0CE0
    agent.py=85C20A0DA6322E4D2B5CB547CF5F43D60F44E10EECC8D770B2B9DAD62A98211E
    memory_engine.py=855770D7B9654CD4CEFAAE5FE67A8C023663121D5F5CD515B920006100B53C8F
    skill_synthesizer.py=F7049C1C24C78F442BBFD19C65A24F8EF9077808D37018F06E148068F3E7DEC9

A post-write integrity check must compare these hashes and verify this document exists. No functional build/test was run because Phase 0 explicitly prohibits building. Document integrity is not feature acceptance evidence.

Actual post-write check exited with code 0 and reported:

    PASS unchanged: START_ORBIT.bat
    PASS unchanged: memory_engine.py
    PASS unchanged: skill_synthesizer.py
    PASS unchanged: agent.py
    PASS study exists: C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT\FEATURE_STUDY.md
    PASS required sections: F1, F2, unverified, approval boundary
    Torvis process count: 0

## 6. Stop point and owner decisions

Phase 0 manual-led study/design is recorded; visible UI verification is still pending because Torvis was not running during checks. Open Torvis and authorize only navigation/observation of the two panels to finish that evidence. Pairing/cloud setup, sending test messages, activating a plugin or changing permissions needs an explicit bounded test authorization; do not silently cause uploads or PC effects.

Before any F1 implementation, approve the architecture and choose the always-on host/inference/data-transfer policy and which conversational memory categories are shared. Decide desktop confirmation/control UI placement after reading the active UI. The bot token should be configured securely, not pasted into this document.

F2 is designed but will not be built with F1. After explicit approval: F1 build -> run -> test -> fix -> re-run -> evidence report -> STOP. Only a later command authorizes F2. This file is NOT permission to implement either feature.
