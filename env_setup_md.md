# Environment Configuration (`ENV_SETUP.md`)

Create `.env.example` and `.env` in the repository root with the following exact variables:

```dotenv
# Google Cloud & Vertex AI Configuration
GOOGLE_GENAI_USE_VERTEXAI=1
GOOGLE_CLOUD_PROJECT=your-gcp-project-id
GOOGLE_CLOUD_LOCATION=us-central1
CLOUD_RUN_REGION=asia-south1

# Cost-Controlled Model Selection ($100 Credit Guardrail)
GEMINI_MODEL=gemini-2.5-flash
GEMINI_LIVE_MODEL=gemini-live-2.5-flash-preview
EMBEDDING_MODEL=text-embedding-004

# Active Domain Pack (Horizontal Core + Vertical Proof)
ACTIVE_DOMAIN_PACK=pmfby_agri

# Local Development vs. Live GCP Services
# Set to true for fast offline/emulator testing; false for live Vertex/Firestore/Trace
USE_LOCAL_EMULATOR=true

# Optional Enterprise Security & RAG Resource IDs (when USE_LOCAL_EMULATOR=false)
VERTEX_RAG_CORPUS_ID=
MODEL_ARMOR_TEMPLATE_ID=
FIRESTORE_DATABASE=(default)
GCS_BUCKET_NAME=fasalsetu-evidence-bucket

# Native ADK OpenTelemetry Observability
OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED=true
ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=true
```