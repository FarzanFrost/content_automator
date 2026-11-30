# ARCH_technical-specs — Core architecture, data models, and system boundaries for Content Automator

---

## Rules

> Hard constraints. AI must follow these unconditionally.

| Rule | Detail |
|------|--------|
| Pure domain logic | Domain models must remain decoupled from specific external delivery mechanisms |
| Explicit schemas | All data exchange models must declare explicit schemas using dataclasses or Pydantic |
| Adapter isolation | External third-party APIs and file sinks must be accessed via adapter interfaces |

---

## Architecture & Data Flow

### 3-Layer System Boundaries
1. **Entrypoint / Orchestration**: CLI or batch entry point. Orchestrators dispatch jobs without embedding business rules.
2. **Processor / Domain Logic**: Content transformations, template rendering, and business calculations.
3. **Data & Storage**: File I/O, cache storage, output serialization, and external repository adapters (`FileRepo`, `GoogleDriveRepo`, `NotebookLMRepo`, `GeminiRepo`).

### State & Storage Registry

| Key / Resource | Type | Scope | Notes |
|----------------|------|-------|-------|
| `GEMINI_IMAGE_API_KEY` | Environment Variable | Global config | API key for Gemini image generation calls |
| `GEMINI_CONCEPTS_API_KEY` | Environment Variable | Global config | API key for Gemini structured concept generation calls |
| `GEMINI_IMAGE_MODEL` | Environment Variable | Global config | Model used for Gemini image generation (default: `gemini-3.1-flash-image`) |
| `GEMINI_CONCEPTS_MODEL` | Environment Variable | Global config | Model used for structured concept generation (default: `gemini-3.1-flash-lite`) |
| `DEFAULT_N_INFOGRAPHICS` | Environment Variable | Global config | Default count for infographic generation (default: 1) |
| `SHORTS_BGM_PATH` | Environment Variable | Global config | Path to background music track for shorts |
| `BASE_OUTPUT_DIR` | Environment Variable | Global config | Root output directory path for project assets |
| `RESOURCES_DIR` | Environment Variable | Global config | Directory path for static external project assets (default: `resources`) |
| `SERVER_NAME` | Environment Variable | Launch config | Gradio host binding address (default: `127.0.0.1`) |
| `SERVER_PORT` | Environment Variable | Launch config | Gradio host port number (default: `7860`) |
| `ProjectState` | Dataclass Object | Session state | Active Gradio session state across lifecycle |
| `SHORT_CANVAS_W` | Constant | Video output | Short-form canvas width: 1080 px |
| `SHORT_CANVAS_H` | Constant | Video output | Short-form canvas height: 1920 px (9:16) |
| `SHORT_MAX_DURATION` | Constant | Video output | Maximum short-form video duration: 60 s |
| `NOTEBOOKLM_STORAGE_PATH` | File Path (`~/.notebooklm/profiles/default/storage_state.json`) | Local auth state | Preserved Google session cookies for `NotebookLMClient` |
| `NOTEBOOKLM_HEADLESS_REAUTH` | Environment Variable | Runtime auth config | Enables silent headless NotebookLM re-auth (`1`) in `NotebookLMRepo._get_client` |
| `LLM_RETRY_MAX_ATTEMPTS` | Environment Variable | Global config | Maximum attempts (initial + retries) for transient LLM failures (default: `4`) |
| `LLM_RETRY_INITIAL_DELAY` | Environment Variable | Global config | Initial backoff delay in seconds before first LLM retry (default: `2.0`) |
| `LLM_RETRY_MAX_DELAY` | Environment Variable | Global config | Maximum backoff delay in seconds between LLM retries (default: `30.0`) |
| `LLM_RETRY_EXP_BASE` | Environment Variable | Global config | Exponential backoff multiplier for LLM retries (default: `2.0`) |

### Data Models & Schemas

| Model | Type | Module | Purpose |
|-------|------|--------|---------|
| `ThumbnailConcept` | Pydantic BaseModel | `app.backend.entities.ai_models` | Structured thumbnail generation directives from Gemini API |
| `ConceptList` | Pydantic BaseModel | `app.backend.entities.ai_models` | Collection container for multiple `ThumbnailConcept` items |
| `ProjectState` | Dataclass | `app.backend.entities.project` | Mutable session state container for Gradio UI lifecycle |
| `AppSettings` | Pydantic BaseSettings | `app.backend.config.settings` | Configuration manager reading `.env` and environment variables |
| `PartialGenerationError` | Exception (`RuntimeError`) | `app.backend.services.automation_service` | Carries `succeeded_paths` when batch image generation fails partially or completely |
| `RetryableEmptyResponseError` | Exception (`ValueError`) | `app.backend.utils.retry` | Raised on empty LLM image/text responses to trigger exponential backoff retries while preserving `ValueError` compatibility |

### Presentation & UI

| Component | Module | Purpose |
|-----------|--------|---------|
| `ContentAutomatorUI` | `app.ui.app` | Class-based Gradio user interface encapsulating reactive layout, event listeners, and session state |
| `main` / `run.py` | `run` | Application launch entry point configuring host/port bindings and initializing UI service |

### Repositories & Adapters

| Repository | Module | Purpose |
|------------|--------|---------|
| `FileRepo` | `app.backend.repositories.file_repo` | Local filesystem project directory structure and versioned markdown storage |
| `GoogleDriveRepo` | `app.backend.repositories.gdrive_repo` | Audio asset download and Drive metadata resolution |
| `NotebookLMRepo` | `app.backend.repositories.notebooklm_repo` | NotebookLM audio source ingestion, summaries, and hashtag generation |
| `GeminiRepo` | `app.backend.repositories.gemini_repo` | Gemini image generation (`_image_client`) and structured concept parsing (`_concepts_client`), each using a dedicated API key and model |

### Services

| Service | Module | Purpose |
|---------|--------|---------|
| `AutomationService` | `app.backend.services.automation_service` | Orchestrator for modular pipeline steps (`generate_notebooklm_artifacts`, `generate_infographics`, `generate_thumbnails`, `create_final_video`, `create_short_video`, `create_short_thumbnail`) and legacy batch phases |
| `NotebookLMAuthService` | `app.backend.services.notebooklm_auth_service` | Session verification, persistent Chrome browser profile management (`fresh=False`), system Chrome detection, and Playwright-driven Google login for NotebookLM |

### Utilities

| Utility | Module | Purpose |
|---------|--------|---------|
| `PromptManager` | `app.backend.utils.prompt_manager` | Factory class producing formatted prompt strings for NotebookLM (summaries, hashtags) and Gemini/Imagen (infographics, concepts, thumbnails) |
| `FFmpegWrapper` | `app.backend.utils.ffmpeg_wrapper` | Async wrapper around ffmpeg CLI for final video, 9:16 short video, and short thumbnail rendering |
| `retry_async` / `is_retryable_llm_error` | `app.backend.utils.retry` | Async exponential backoff with jitter and transient error classification for Gemini and NotebookLM calls |

---

## Reference

| Item | Value | Notes |
|------|-------|-------|
| Intermediate Data Format | JSON | Validated structured exchange |
| Output Format | Markdown / Text / Media | Generated deliverables |

---

## Edge Cases

- **Interrupted File Writes**: Write new artifacts to temporary files before atomic rename to avoid corrupted partial outputs.
- **9:16 Short-Form Scaling**: `FFmpegWrapper` short methods use a `-vf` split filtergraph (`split[v1][v2]`) — blur-fill background scaled to 1080×1920 with `boxblur=20:10`, foreground scaled to fit inside 1080×1920 (`force_original_aspect_ratio=decrease`) and centered (`(main_w-overlay_w)/2:(main_h-overlay_h)/2`) — to avoid black bars and distortion on 9:16 canvases sourced from 16:9 thumbnails.
- **Audio Stream Copy & Pixel Format Compatibility**: `FFmpegWrapper.create_final_video` and `create_short_video` use stream copy (`-c:a copy`) for instant lossless audio integration without re-encoding, paired with `-shortest` and `-pix_fmt yuv420p` to guarantee video playback compatibility across web browsers, mobile players, and QuickTime.
- **Islamic Compliance in Prompts**: `PromptManager.get_thumbnail_prompt` enforces `Also to make the resulting thumbnail islamic, avoid generating eyes` and styling similarity to reference image. Do not remove or make this conditional.
- **NotebookLM Prompt Delegation**: `NotebookLMRepo` delegates all audio question synthesis (`get_summary_prompt`, `get_hashtags_prompt`) to `PromptManager`, supporting dependency injection and centralizing prompt mutations.
- **Non-blocking Background Task GC Prevention**: In `AutomationService.phase_1_process`, spawned background `asyncio` tasks for infographic generation must be retained in an in-memory set (`_background_tasks`) until completion to prevent garbage collection before execution finishes.

- **Phase 2 Prerequisite Validation**: `AutomationService.phase_2_process` requires `ProjectState.selected_infographic_path` to be non-empty before initiating downstream concept, thumbnail, or video rendering. Raises `ValueError` if missing.
- **Concept & Thumbnail Concurrency**: `AutomationService.phase_2_process` dispatches $k+1$ concept generation prompts concurrently ($1$ base + $k$ themes) and flattens outputs to $3 \times (k+1)$ concepts, generating all thumbnails in parallel before video composition.
- **Gradio State Dataclass Serialization**: In `ContentAutomatorUI.build_ui`, `gr.State` must be initialized with an instantiated dataclass (`gr.State(value=ProjectState())`) rather than the dataclass class type to satisfy Gradio's internal `dataclasses.asdict` conversion.
- **Lazy UI Dependency Resolution**: `ContentAutomatorUI` resolves `AutomationService` and `FileRepo` via lazy property getters rather than direct instantiation in `__init__`, allowing UI construction and inspection without triggering external client authentication during testing or offline environments.
- **Hashtag Selection Clamping**: `ContentAutomatorUI.on_hashtag_change` clamps user hashtag selections to a strict maximum of 2, updating session state and restoring UI selections immediately upon change.
- **Static Resource Resolution & Fallback**: In `AutomationService.phase_2_process`, when static asset `shorts_video_fancy.mp4` exists in `RESOURCES_DIR`, it is copied into `project_dir` and returned in the deliverables list; otherwise, the pipeline falls back seamlessly to the generated `shorts_video.mp4`.
- **Gradio Gallery Event Value Extraction**: In `ContentAutomatorUI._extract_path_from_event`, gallery `.select()` events extract file paths across varying Gradio versions and payload formats (dict with image object, dict with caption, raw string, or tuple list) to ensure robust state synchronization.
- **NotebookLM Client Async Context Lifecycle**: In `NotebookLMRepo`, `_get_client` is decorated with `@asynccontextmanager` ensuring `NotebookLMClient` is entered and exited via `async with` blocks during `generate_summary` and `generate_hashtags`, preventing unhandled session disconnects or hanging connections.
- **NotebookLM Session Cookie Verification**: `NotebookLMAuthService.is_authenticated` asserts that `storage_state.json` contains both `SID` and `__Secure-1PSIDTS` cookies required by Google services; missing tokens indicate expired or partial sessions.
- **Phase 1 NotebookLM Authentication Gate**: Both live `ContentAutomatorUI.on_start_notebooklm` and legacy `on_start_phase_1` validate `auth_service.is_authenticated()` prior to dispatching processing, returning a direct user prompt to login if unauthenticated and preventing downstream ingestion failures.
- **Gemini Developer API Image Modality**: `GeminiRepo.generate_image` uses `generate_content` with `types.GenerateContentConfig(response_modalities=['IMAGE'])` to support Gemini Developer API mode without requiring Vertex AI enterprise endpoints.
- **Gemini Split Client Architecture**: `GeminiRepo` maintains two separate `genai.Client` instances — `_image_client` (keyed by `GEMINI_IMAGE_API_KEY`, model `GEMINI_IMAGE_MODEL`) and `_concepts_client` (keyed by `GEMINI_CONCEPTS_API_KEY`, model `GEMINI_CONCEPTS_MODEL`) — allowing independent quota, project, and model configuration per operation type. Both clients are injectable for testing.
- **Safe Background Image Generation**: `AutomationService._safe_generate_image` wraps `GeminiRepo.generate_image` in a try/except, logging errors without re-raising, so background task failures never surface as unhandled exceptions in the Gradio event loop.
- **Gradio Output Path Whitelisting & Placeholders**: `run.py` whitelists `BASE_OUTPUT_DIR` in `demo.launch(allowed_paths=[...])`, and `AutomationService.phase_1_process` writes immediate placeholder PNG files to disk, ensuring Gradio file cache validation passes before async image generation completes.
- **Phase 1 Background Task Completion (Legacy)**: `ContentAutomatorUI.on_start_phase_1` awaits any pending `service._background_tasks` before returning to Gradio, ensuring completed full-resolution infographics are loaded into `gr.Gallery` without stale/blank caches.
- **Authoritative Project Path Resolution**: `ContentAutomatorUI.on_select_infographic` and `on_select_thumbnail` resolve selected paths from Gradio's temp cache back to canonical files in `project_dir` (`infographics/` or `thumbnails/`).
- **Even Dimension Padding in Video Encoding**: `FFmpegWrapper.create_final_video` applies `-vf "pad=ceil(iw/2)*2:ceil(ih/2)*2"` ensuring video dimensions are divisible by 2 for `libx264` + `yuv420p` encoding.
- **Shorts BGM Autodetection & Fancy Video Rendering**: In `AutomationService.phase_2_process`, if `shorts_bgm_dont_delete.m4a` exists in `RESOURCES_DIR` and no explicit `_bgm_path` is configured, it is selected as the BGM track and rendered via `create_short_video` directly to `shorts_video_fancy.mp4`.
- **Fast Video Encoding Presets**: `FFmpegWrapper.create_final_video` and `create_short_video` apply `-preset veryfast` alongside `-tune stillimage` to accelerate static image video encoding without quality loss, reducing full-sermon encode durations from ~10 minutes to under ~60 seconds.
- **Phase 2 Real-Time Progress Tracking (Legacy)**: `ContentAutomatorUI.on_confirm_infographic` wires `gr.Progress` into `AutomationService.phase_2_process`, providing visual feedback across concept generation, parallel thumbnail rendering, and FFmpeg video encoding.
- **Chained Phase 1 Execution**: In `ContentAutomatorUI.build_ui`, `phase1_btn.click` (and `retry_notebooklm_btn.click`) triggers `on_start_notebooklm`, resets `confirm_infographic_btn` and `confirm_thumbnail_btn` to `interactive=True` on non-error `.success()`, and chains via `.success(...)` to `on_generate_infographics` (which skips if `upstream_status` starts with `"Error"`).
- **Isolated Parallel Media Rendering**: `confirm_infographic_btn` disables immediately upon valid click (`gr.update(interactive=False)`) and attaches 3 concurrent event listeners (`on_create_final_video`, `on_create_short_video`, `on_generate_thumbnails`). Each output UI block displays its own isolated loading spinner and dedicated Retry button on failure.
- **Selected 16:9 Thumbnail for Short Thumbnail**: `create_short_thumbnail` strictly targets `state.selected_thumbnail_path` (16:9 thumbnail selected in Step 4 and confirmed via `confirm_thumbnail_btn`), preventing aspect-ratio distortions and errors from using infographics.
- **Summary Sanitization**: `clean_summary` in `automation_service` strips markdown formatting (`#`, `*`, `---`), inline citations (`[1]`, `[1, 2]`), and collapses 3+ consecutive newlines to 2 before persisting `v1_auto.md`. Runs on raw NotebookLM output before state and file storage.
- **Infographic 16:9 Aspect Ratio**: `PromptManager.get_infographic_prompt` includes `(16:9 ratio)` directive in the Gemini image generation prompt, ensuring generated infographics match the video frame aspect ratio.
- **Dual Video Description Files**: `ContentAutomatorUI.on_save_edited_summary` writes `final_video_description.md` (with `#IslamicReminder`) and `short_video_description.md` (with `#IslamicShorts`), each containing audio filename, hashtags, common tag, summary, and disclaimer. Replaces legacy single `v2_edited.md` output.
- **NotebookLM Persistent Browser Profile & System Chrome**: `NotebookLMAuthService._run_browser_login` sets `fresh=False` in `prepare_login_paths` to preserve the persistent browser profile directory (`~/.notebooklm/profiles/default/browser_profile`), eliminating repeated credential entry and 2FA prompts across logins. `_get_preferred_browser` detects and prioritizes installed Google Chrome (`C:/Program Files/Google/Chrome/Application/chrome.exe`) over bundled Chromium.
- **NotebookLM Session Keepalive & Headless Auto-Renewal**: `NotebookLMRepo._get_client` initializes `NotebookLMClient.from_storage(keepalive=600, allow_headless=True)` and sets `NOTEBOOKLM_HEADLESS_REAUTH=1`. Periodic keepalive calls `RotateCookies` every 10 minutes to prevent token expiration during execution. If session cookies expire after inactivity, client performs silent headless re-auth in the background against the persistent browser profile without user interruption.
- **Idempotent Per-Component Retries & Atomic Outputs**: `ProjectState.drive_link` tracks the active URL so `AutomationService.generate_notebooklm_artifacts` skips re-downloading existing local audio on retry and preserves `partial_state` if NotebookLM fails mid-step. `generate_infographics` and `generate_thumbnails` check `_is_valid_generated_image` (excluding missing, empty, or 1×1 `_PLACEHOLDER_PNG` files) to regenerate only missing/failed images, persisting `thumbnails/concepts.json` (invalidated on infographic, theme, or summary changes) and raising `PartialGenerationError` with `succeeded_paths` on partial failure. `FFmpegWrapper` renders to `.tmp_<name>` and atomically replaces the target file on success (unlinking `.tmp_` on error), and `create_short_video` atomically copies `shorts_video_fancy.mp4`.
- **LLM Exponential Backoff Retries**: `GeminiRepo` (`generate_image`, `generate_structured_concepts`) and `NotebookLMRepo` (`notebooks.create`, `sources.add_file`, `chat.ask`) wrap remote LLM/RPC calls in `retry_async` configured via `AppSettings.LLM_RETRY_*`. Transient rate-limit (`429`), high-demand/server (`5xx`, `UNAVAILABLE`, `RESOURCE_EXHAUSTED`), network/timeout, and `RetryableEmptyResponseError` failures back off exponentially with jitter; auth (`AuthError`) and non-retryable client (`400`/`403`/`404`) errors fail immediately. `NotebookLMRepo._ingest_and_ask` retries `chat.ask` independently inside the active client context so transient query failures do not recreate duplicate notebooks or re-upload audio.

---

*v0.1.0 — 2026-10-10*
