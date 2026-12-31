# agentic-doc-starter
Polyglot Agentic AI monorepo template: Next.js (Vercel AI SDK + Zod) &amp; FastAPI (Pydantic AI + Docling + LlamaIndex) with OpenAPI-driven contract sync and local-to-cloud LLM routing (Ollama/MLX → Azure/Anthropic).

## Setup

1. Install the host tools that the package managers cannot install (PDF parsing needs Tesseract):
   - Linux: `sudo apt-get install -y tesseract-ocr tesseract-ocr-jpn tesseract-ocr-eng`
   - macOS: `brew install tesseract tesseract-lang`
2. `cp .env.example .env`. `mise run` tasks load it; a service started by hand does not.
3. `mise run setup` installs dependencies and checks the prerequisites.
4. Set the Ollama context length on the Ollama **server**, for example
   `OLLAMA_CONTEXT_LENGTH=8192 ollama serve` (16 GB machines). The OpenAI-compatible API the
   services use cannot set it per request, and Ollama silently truncates longer input.

A production container image of the document service must also include Tesseract and the
language data.
