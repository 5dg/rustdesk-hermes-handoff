# RustDesk + Hermes Agent Handoff Skill

A GitHub-ready Hermes Agent skill for:

- controlling an explicitly authorized device through an existing RustDesk connection;
- staying in the exact same Hermes conversation through **Remote Takeover**; and
- relocating a Hermes conversation to another device with a verified, credential-free session-state bundle.

## Important model

**Best option: Remote Takeover.** From the second device, use RustDesk to open the first device, where Hermes is already running. You are controlling the original Hermes desktop, so the conversation is exactly the same without copying anything.

**Relocation option:** this repository includes a helper that snapshots only Hermes' `state.db`, transfers it using RustDesk File Transfer, and resumes the specified conversation on the destination. The bundle excludes `auth.json`, `config.yaml`, and provider credentials.

## Install the skill

Clone this repository, then copy or symlink its folder into your Hermes skills directory:

```bash
git clone https://github.com/YOUR-ACCOUNT/rustdesk-hermes-handoff.git
mkdir -p ~/.hermes/skills
ln -s "$(pwd)/rustdesk-hermes-handoff" ~/.hermes/skills/rustdesk-hermes-handoff
```

Start a new Hermes session after installation so its skill loader discovers the new package.

Both devices need RustDesk and Hermes Agent installed. They also need separately configured model/provider credentials because those are intentionally never transferred.

## Relocate a conversation

On the source device:

```bash
hermes sessions list --limit 20
python3 scripts/hermes_handoff.py prepare --session-id <SESSION_ID> --output-dir ~/Downloads
python3 scripts/hermes_handoff.py verify ~/Downloads/hermes-handoff-*.zip
```

Transfer the generated ZIP through **RustDesk File Transfer**. Do not transfer the whole `~/.hermes` folder.

On the destination:

```bash
python3 scripts/hermes_handoff.py verify ~/Downloads/hermes-handoff-*.zip
python3 scripts/hermes_handoff.py install ~/Downloads/hermes-handoff-*.zip --yes-replace
hermes --resume <SESSION_ID>
```

`install` backs up the destination `state.db` before replacing it. It needs `--yes-replace` because it replaces the destination's local session store. Restart Hermes first if it is already open.

## Security boundaries

This package refuses to automate RustDesk consent/password dialogs. The device owner must complete those themselves. It also does not enable unattended access, copy tokens, bypass authentication, or create live synchronization between devices.

For detailed safe workflows, see [`SKILL.md`](SKILL.md).

## License

MIT.
