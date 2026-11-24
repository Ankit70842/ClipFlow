# Module map

| Capability | Contract | Step 1 status |
|---|---|---|
| Source providers | backend/providers/contracts.py: SourceProvider | Interface, no scraping/downloading |
| Discovery | backend/pipeline/contracts.py: ClipDiscovery | Interface |
| Highlights | HighlightAnalysis | Interface |
| Transcription | Transcription | Interface |
| Commentary | CommentaryGeneration | Interface; substantive original analysis required |
| Video processing | VideoProcessing | Interface; FFmpeg integration deferred |
| Publishing | Publishing | Interface; blocked by RightsGate |
| Analytics | Analytics | Interface |
| Credentials | CredentialStore / WindowsCredentialStore | Fail-closed Windows adapter placeholder |
| Background workers | backend/workers | Working persistent demonstration queue |

No interface-only component claims operational functionality. Real providers must be implemented and tested in subsequent steps, with permission checks on entry and immediately before publication. Automation is not evidence of authorization. Provider outputs and future model responses are untrusted data and must never become executable code or shell arguments.
