# Module map

| Capability | Contract | Current status |
|---|---|---|
| Source providers | backend/providers/models.py: MetadataProvider | Working deterministic synthetic/local/submission inbox providers; external adapters offline only |
| Discovery | backend/discovery/engine.py | Working persistent scheduling, metadata refresh, identity dedupe and candidate selection |
| Highlights | HighlightAnalysis | Interface |
| Transcription | Transcription | Interface |
| Commentary | CommentaryGeneration | Interface; substantive original analysis required |
| Video processing | VideoProcessing | Interface; FFmpeg integration deferred |
| Publishing | Publishing | Interface; blocked by RightsGate |
| Analytics | Analytics | Interface |
| Credentials | CredentialStore / WindowsCredentialStore | Fail-closed Windows adapter placeholder |
| Background workers | backend/workers | Working persistent demonstration queue |

Scoring and candidate handoffs are implemented under backend/discovery. Rights, discovery settings, provider health, history and outreach drafts have functional API/UI surfaces. No interface-only component claims operational functionality. External live providers must be authenticated and tested in subsequent steps, with permission checks on entry and immediately before publication. Automation is not evidence of authorization. Provider outputs and future model responses are untrusted data and must never become executable code or shell arguments.
