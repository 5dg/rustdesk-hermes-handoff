# Automatic RustDesk Handoff

## Scope

This workflow removes recurring user steps after the owner completes one-time setup. It relies on Hermes Computer Use to operate the RustDesk GUI and the destination desktop. RustDesk remains the remote-control/file-transfer transport; the handoff helper moves one selected Hermes session.

## One-time owner setup on every device

1. Install RustDesk, Hermes Agent, and this package.
2. Configure RustDesk unattended access **personally** between your own devices. Do not put the permanent password in this repository, the device registry, prompts, or chat.
3. Install and validate Computer Use:

   ```bash
   hermes computer-use install
   hermes computer-use doctor
   ```

4. Start Hermes once and independently configure its model/provider credentials.
5. Copy `templates/devices.example.json` to a private location, enter only trusted aliases and RustDesk IDs, then validate it:

   ```bash
   python3 scripts/devices.py ~/.config/hermes-rustdesk/devices.json
   ```

## Automatic command contract

When the user says, "Move this chat to office-desktop", the agent must:

1. Resolve the current session ID. Never guess if it cannot identify the active session.
2. Query the private device registry and require an enabled, exact alias.
3. Create and verify the one-session handoff bundle locally.
4. Capture the RustDesk application with Computer Use, connect only to the registry's RustDesk ID, and wait for the pre-authorized unattended connection.
5. Use RustDesk File Transfer to copy only the generated bundle to the destination's downloads directory.
6. In the remote desktop, quit Hermes Desktop, verify/import the bundle using the destination's local helper, then launch Hermes and resume the transferred session.
7. Verify that the resumed session is visible and report the result.

## Hard stops

- No unknown device aliases or manually supplied RustDesk IDs without explicit user approval.
- Never type a RustDesk password, 2FA code, API key, or provider token.
- Never click security prompts, OS password dialogs, or RustDesk consent dialogs.
- If unattended access is not already configured, stop and ask the owner to complete that one-time setup.
- If Computer Use or RustDesk is unavailable, report the concrete prerequisite failure rather than pretending the handoff occurred.

## Operational note

This gives unattended operation after setup, but not real-time session synchronization. A handoff is still a point-in-time transfer. For live access to the exact running conversation, use RustDesk Remote Takeover instead.
