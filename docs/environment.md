# Portable environment notes

ClipFlow is developed for Windows and uses Python for its local API and workers, plus Node.js for the dashboard build. The supported versions and fresh-checkout commands are maintained in the [README](../README.md); exact Python and frontend dependencies are listed in their respective requirements and lock files.

Owner-only Google workflows read the account address from `CLIPFLOW_OWNER_EMAIL`. Set it in the process environment before launching ClipFlow. Do not commit account-specific values, OAuth client files, tokens, local databases, media, model files, or machine-specific environment reports.

Optional media and model integrations depend on separately configured local tools and assets. Their availability is not implied by the base installation, and model downloads or paid services are not part of setup.
