# Security notes

H.Y.G.E.I.A. is a local, single-user health-data application. It has no
authentication layer and does not encrypt the SQLite vault or JSON journal at
rest. Anyone who can read the configured data directory can read the record.
The operating-system account and filesystem permissions are therefore part of
the threat model.

The default LLM path is offline. Hosted text calls pass through the privacy
gate and identifier redaction; image calls are separately disabled by default
because pixels cannot be redacted reliably. `local_only=true` is the strongest
available setting. Redaction is not de-identification: measurements can remain
identifying.

The MCP server allows read-only tools and analysis. Tools that write the vault
are blocked over MCP by default and must be performed through an explicitly
confirmed local interface. H.Y.G.E.I.A. has no order-placement capability.

This project is alpha software and is not a medical device. The triage screen,
reference ranges, interaction table, import fidelity, and hosted-model path
require external evaluation before safety or accuracy claims are appropriate.

For a suspected vulnerability, open a private security report with a minimal
reproduction and do not include real health data. Until a dedicated security
contact is published, use the repository owner's private contact channel.
