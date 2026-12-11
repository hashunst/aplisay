import OpenAiCompatible from './openai-compatible.js';

/**
 * Local model served by the host's OpenAI-compatible inference server
 * (sparkinfer, the same model this machine runs in pi). The API container
 * reaches it through host.docker.internal, which compose.yaml maps for the
 * api service.
 *
 * Enabled when LOCAL_API_KEY is set. Endpoint and model id come from
 * LOCAL_MODEL_BASE_URL / LOCAL_MODEL_ID (defaults match this deployment).
 * Text-only: it serves headless `text:` agents (no voice legs of its own).
 *
 * @class Local
 * @extends {OpenAiCompatible}
 */
class Local extends OpenAiCompatible {

  static allModels = [
    [
      process.env.LOCAL_MODEL_ID || 'qwen4-35b-a3b-ud-iq4_xs',
      `Local ${process.env.LOCAL_MODEL_ID || 'qwen4-35b-a3b-ud-iq4_xs'} (sparkinfer on the host)`,
    ],
  ].map(([name, description]) => ([`${this.name.toLowerCase()}/${name}`, description]));

  static get needKey() {
    return { LOCAL_API_KEY: process.env.LOCAL_API_KEY };
  }

  static baseURL = process.env.LOCAL_MODEL_BASE_URL || 'http://host.docker.internal:8087/v1';
  static apiKeyEnv = 'LOCAL_API_KEY';
  // vLLM-style servers take the classic param name.
  static maxTokensParam = 'max_tokens';
  static provider = 'local';
}

export default Local;
