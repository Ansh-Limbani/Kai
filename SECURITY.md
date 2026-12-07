# Security Policy

## Local Secret Protection
- **Windows DPAPI Encryption**: All LLM and voice API keys are encrypted locally using Windows Data Protection API (`CryptProtectData` / `CurrentUser` scope) and stored outside the repository under `%APPDATA%\KAI\`. Plaintext secrets are never committed or logged.
- **No Unsolicited Telemetry or Silent Mic Activation**: Voice capture starts only upon explicit user opt-in (Push-to-Talk or explicit Background/Live Voice toggle) with clear visual indicators in both the Studio header and floating companion.

## Action Execution Guardrails
- **Shell Blocklist**: Destructive system commands (disk formatting, recursive root deletion, system shutdown/reboot exploits, raw credential dumping) are strictly blocked before execution.
- **Interactive Confirmations & Permission Profiles**: Users control granular permissions (`allow_application_launch`, `allow_file_operations`, `allow_ui_automation`, `allow_shell_commands`, `confirm_destructive_actions`, `confirm_external_actions`) and can halt all active operations anytime via Emergency Stop (`Ctrl+Shift+X`).
- **Verified File Operations**: Copy/move/rename steps verify destination existence and byte sizes and refuse silent overwrites.
- **Local API Hardening**: The loopback API only accepts the desktop's known origins and rejects attachments larger than 25 MB before they can fill the local data directory.

## Reporting a Vulnerability
Please open a GitHub Security Advisory (or email the repository maintainer privately via GitHub profile contact) with steps to reproduce, scope, and potential impact. Do not post active API tokens or personal credentials in public issues.
