#!/usr/bin/env node
/**
 * MCP no oficial: flujo conversacional completo con ISA (agente de UnifyApps).
 *
 * Envuelve la misma lógica que ya tenías en server.js + test-conversation-flow.js
 * (login vía JWT RS256 firmado con tu llave privada + get-or-create-case +
 * conversación por SSE/polling + close-case), pero expuesta como herramientas
 * MCP en vez de un proxy HTTP + script de prueba separados.
 *
 * Requiere: external-login-private-key.pem (tu llave privada, NO se incluye aquí).
 */

import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';
import fs from 'fs';
import path from 'path';
import crypto from 'crypto';
import { fileURLToPath } from 'url';
import { fetchConsultoraFormData, SUPPORTED_PAIS_ISO_LIST } from './portal.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// ---------------------------------------------------------------------------
// Configuración (variables de entorno)
// ---------------------------------------------------------------------------

const UA_HOST_NAME = process.env.UA_HOST_NAME || 'https://uat-unifyapps-resources.belcorp.biz';
const UA_APPLICATION_ID = process.env.UA_APPLICATION_ID || 'belcorpchat';
const UA_IDP_ID = process.env.UA_IDP_ID || '6768337c2c67d83501f7c614';

const UA_URL_AUTH = '/auth/createUserExternalLoginSession';
const UA_URL_LOGIN = '/auth/login';
const UA_URL_USER_CONTEXT = '/api/user-context?includeRoles=true';
const UA_URL_WORKFLOW_EXECUTE = '/api/workflow/execute/node';
const UA_URL_SSE = '/api/workflow/execute/node/sse';

const UA_CASE_WORKFLOW_NAME = process.env.UA_CASE_WORKFLOW_NAME || 'Get or create case';
const UA_CASE_AUTOMATION_ID = process.env.UA_CASE_AUTOMATION_ID || '678257b9fbc5d54d8ab974a9';
const UA_CASE_AI_AGENT_ID = process.env.UA_CASE_AI_AGENT_ID || 'e_675d12a3811a3c4a299aff46';
const UA_CASE_COPILOT_TYPE = process.env.UA_CASE_COPILOT_TYPE || 'AI_AGENT';
const UA_CASE_CALLABLE_ID = process.env.UA_CASE_CALLABLE_ID || 'e_6787c5b8a8bfa205358c1412';

const UA_CLOSE_CASE_WORKFLOW_NAME = process.env.UA_CLOSE_CASE_WORKFLOW_NAME || 'Case closure';
const UA_CLOSE_CASE_AUTOMATION_ID = process.env.UA_CLOSE_CASE_AUTOMATION_ID || '6788166114d7fb7882b873d7';
const UA_CLOSE_CASE_CALLABLE_ID = process.env.UA_CLOSE_CASE_CALLABLE_ID || 'e_6788b53ca8bfa205358c2fc9';

const UA_ISA_API_HOST = process.env.UA_ISA_API_HOST || 'https://unifyapps.uat.belcorp.biz';
const UA_URL_ISA_CONVERSATION = '/api-endpoint/isaConversation/isaConversation';
// Sin default a propósito: es una credencial real, no un id de entidad — un fallback hardcodeado
// acá terminaría commiteado si este repo se comparte/sube.
const UA_ISA_API_TOKEN = process.env.UA_ISA_API_TOKEN;
const UA_SSE_AUTOMATION_ID = process.env.UA_SSE_AUTOMATION_ID || '67bdf597ba32d908560a680f';

const UA_CONVERSATION_POLL_INTERVAL_MS = Number(process.env.UA_CONVERSATION_POLL_INTERVAL_MS || 1500);
const UA_CONVERSATION_MAX_WAIT_MS = Number(process.env.UA_CONVERSATION_MAX_WAIT_MS || 25000);

const UA_UPSTREAM_ORIGIN = process.env.UA_UPSTREAM_ORIGIN || 'https://sb2ppr.somosbelcorp.com';
const UA_UPSTREAM_REFERER = process.env.UA_UPSTREAM_REFERER || `${UA_UPSTREAM_ORIGIN}/`;
const UA_UPSTREAM_USER_AGENT =
  process.env.UA_UPSTREAM_USER_AGENT ||
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 Edg/150.0.0.0';

const PRIVATE_KEY_PATH =
  process.env.PRIVATE_KEY_PATH || path.join(__dirname, 'external-login-private-key.pem');

// ---------------------------------------------------------------------------
// Helpers HTTP / JWT (misma lógica que server.js y test-conversation-flow.js)
// ---------------------------------------------------------------------------

async function upstreamFetch(method, url, body, headers = {}) {
  const opts = {
    method,
    headers: {
      Accept: '*/*',
      Origin: UA_UPSTREAM_ORIGIN,
      Referer: UA_UPSTREAM_REFERER,
      'User-Agent': UA_UPSTREAM_USER_AGENT,
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...headers
    },
    ...(body ? { body: JSON.stringify(body) } : {})
  };

  const res = await fetch(url, opts);
  const text = await res.text();
  let parsed;
  try {
    parsed = text ? JSON.parse(text) : {};
  } catch {
    parsed = { raw: text };
  }

  if (!res.ok) {
    throw new Error(`Upstream error (${res.status}): ${parsed.message || parsed.error || text || 'Unknown error'}`);
  }
  return parsed;
}

const postJson = (url, body, headers) => upstreamFetch('POST', url, body, headers);
const getJson = (url, headers) => upstreamFetch('GET', url, undefined, headers);

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function b64url(input) {
  const buf = typeof input === 'string' ? Buffer.from(input) : input;
  return buf.toString('base64').replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
}

function signExternalLoginJwt(identityProviderId, formData, privateKeyPem) {
  const header = { alg: 'RS256', typ: 'JWT', kid: identityProviderId };
  const unsigned = `${b64url(JSON.stringify(header))}.${b64url(JSON.stringify(formData))}`;
  const signature = crypto.sign('RSA-SHA256', Buffer.from(unsigned), privateKeyPem);
  return `${unsigned}.${b64url(signature)}`;
}

function loadPrivateKey() {
  if (!fs.existsSync(PRIVATE_KEY_PATH)) {
    throw new Error(
      `No se encontró la llave privada en ${PRIVATE_KEY_PATH}. Configura PRIVATE_KEY_PATH o coloca ` +
        `external-login-private-key.pem en esta carpeta.`
    );
  }
  return fs.readFileSync(PRIVATE_KEY_PATH, 'utf8');
}

async function fetchConversationResult(caseId, headers) {
  return postJson(`${UA_ISA_API_HOST}${UA_URL_ISA_CONVERSATION}`, { caseId }, headers);
}

async function pollConversationResult(caseId, headers, baselineMessage) {
  const deadline = Date.now() + UA_CONVERSATION_MAX_WAIT_MS;
  let lastResult = null;

  while (Date.now() < deadline) {
    lastResult = await fetchConversationResult(caseId, headers);
    if (lastResult && lastResult.message && lastResult.message !== baselineMessage) {
      return lastResult;
    }
    await sleep(UA_CONVERSATION_POLL_INTERVAL_MS);
  }
  return lastResult;
}

// ---------------------------------------------------------------------------
// Pasos del flujo (idénticos en espíritu a test-conversation-flow.js)
// ---------------------------------------------------------------------------

async function doLogin({ username, name, email, consultoraId, paisIso, documentoToken }) {
  if (!documentoToken) {
    throw new Error(
      'Falta documentoToken en el formData de la consultora — no se usa ningún valor por defecto a ' +
        'propósito (reutilizar el token de otra consultora hace que ISA responda con datos de la ' +
        'consultora equivocada).'
    );
  }

  const privateKeyPem = loadPrivateKey();

  const formData = {
    username,
    name,
    email,
    customProperties: {
      consultoraId,
      paisISO: paisIso,
      deviceType: 'desktop',
      token: documentoToken
    }
  };

  const jwt = signExternalLoginJwt(UA_IDP_ID, formData, privateKeyPem);

  const { sessionId } = await postJson(
    `${UA_HOST_NAME}${UA_URL_AUTH}`,
    { identityProviderId: UA_IDP_ID, formData },
    { Authorization: `Bearer ${jwt}`, 'x-ua-app': UA_APPLICATION_ID }
  );

  const loginResult = await postJson(
    `${UA_HOST_NAME}${UA_URL_LOGIN}?externalSessionId=${encodeURIComponent(sessionId)}`,
    { identityProviderId: UA_IDP_ID, formData: { externalSessionId: sessionId } },
    { 'x-ua-app': UA_APPLICATION_ID }
  );

  const authToken = loginResult.authToken;
  if (!authToken) {
    throw new Error(`No se recibió authToken en la respuesta de login: ${JSON.stringify(loginResult)}`);
  }
  return authToken;
}

async function getOrCreateCase(authToken) {
  const userContext = await getJson(`${UA_HOST_NAME}${UA_URL_USER_CONTEXT}`, {
    'x-ua-app': UA_APPLICATION_ID,
    'x-ua-at': authToken
  });

  const userId = userContext?.user?.id;
  if (!userId) {
    throw new Error(`No se pudo resolver userId desde user-context: ${JSON.stringify(userContext)}`);
  }

  const requestId = `req_${crypto.randomBytes(4).toString('hex')}`;
  const workflowResponse = await postJson(
    `${UA_HOST_NAME}${UA_URL_WORKFLOW_EXECUTE}?name=${encodeURIComponent(UA_CASE_WORKFLOW_NAME)}&requestId=${requestId}`,
    {
      context: { appName: 'callables', resourceName: 'callables_call_automation', resourceVersion: 25 },
      id: UA_CASE_CALLABLE_ID,
      inputs: {
        automationId: UA_CASE_AUTOMATION_ID,
        runtimeConnections: {},
        version: '-1',
        parameters: {
          copilotType: UA_CASE_COPILOT_TYPE,
          aiAgentId: UA_CASE_AI_AGENT_ID,
          userId: String(userId),
          __internals__: { m: 'RUNNER', s: 'homepage', c: 'DELTA_MATRIX', p: 'browser' }
        },
        synchronous: true
      },
      options: {}
    },
    { 'x-ua-app': UA_APPLICATION_ID, 'x-ua-at': authToken }
  );

  const caseId = workflowResponse?.response?.caseId;
  if (!caseId) {
    throw new Error(`No se pudo crear/obtener el caseId: ${JSON.stringify(workflowResponse)}`);
  }
  return { userId, caseId };
}

async function sendMessageAndWait(authToken, caseId, message) {
  if (!UA_ISA_API_TOKEN) {
    throw new Error(
      'Falta UA_ISA_API_TOKEN en el entorno. Configúralo en tu claude_desktop_config.json/mcp.json ' +
        '(no tiene valor por defecto a propósito, es una credencial real).'
    );
  }
  const conversationHeaders = {
    'x-ua-app': UA_APPLICATION_ID,
    'api-token': UA_ISA_API_TOKEN,
    Cookie: `_at=${authToken}`
  };

  const baseline = await fetchConversationResult(caseId, conversationHeaders).catch(() => null);

  await postJson(
    `${UA_HOST_NAME}${UA_URL_SSE}`,
    {
      context: { appName: 'callables', resourceName: 'callables_call_automation_streaming' },
      inputs: {
        automationId: UA_SSE_AUTOMATION_ID,
        synchronous: true,
        parameters: {
          copilotType: UA_CASE_COPILOT_TYPE,
          caseId,
          message,
          messageContentType: 'PLAIN_TEXT',
          aiAgentId: UA_CASE_AI_AGENT_ID
        }
      }
    },
    { 'x-ua-app': UA_APPLICATION_ID, 'x-ua-at': authToken }
  );

  return pollConversationResult(caseId, conversationHeaders, baseline?.message);
}

async function closeCase(authToken, caseId, userId) {
  const requestId = `req_${crypto.randomBytes(4).toString('hex')}`;
  const workflowResponse = await postJson(
    `${UA_HOST_NAME}${UA_URL_WORKFLOW_EXECUTE}?name=${encodeURIComponent(UA_CLOSE_CASE_WORKFLOW_NAME)}&requestId=${requestId}`,
    {
      context: { appName: 'callables', resourceName: 'callables_call_automation', resourceVersion: 25 },
      id: UA_CLOSE_CASE_CALLABLE_ID,
      inputs: {
        automationId: UA_CLOSE_CASE_AUTOMATION_ID,
        runtimeConnections: {},
        version: '-1',
        parameters: {
          caseId,
          copilotType: UA_CASE_COPILOT_TYPE,
          aiAgentId: UA_CASE_AI_AGENT_ID,
          userId: String(userId),
          __internals__: { m: 'RUNNER', s: 'homepage', c: 'DELTA_MATRIX', p: 'browser' }
        },
        synchronous: true
      },
      options: {}
    },
    { 'x-ua-app': UA_APPLICATION_ID, 'x-ua-at': authToken }
  );
  return workflowResponse?.response?.result;
}

// ---------------------------------------------------------------------------
// Estado en memoria de sesiones activas (para no reexponer authToken al LLM)
// ---------------------------------------------------------------------------

const sessions = new Map(); // sessionId -> { authToken, caseId, userId }

function newSessionId() {
  return `sess_${crypto.randomBytes(6).toString('hex')}`;
}

// ---------------------------------------------------------------------------
// MCP server
// ---------------------------------------------------------------------------

const mcp = new McpServer({ name: 'isa-conversation', version: '1.0.0' });

mcp.registerTool(
  'start_conversation',
  {
    title: 'Iniciar conversación con ISA como una consultora',
    description:
      'Hace login real como esa consultora (documento + país) en el portal de consultoras vía un Chromium ' +
      'headless (Playwright), resuelve de ahí su documentoToken real, y con eso crea/obtiene un caso de ' +
      'conversación con ISA. Hace acciones reales contra el ambiente UAT (login + creación de caso), no es ' +
      'de solo lectura. Devuelve un sessionId para usar en send_message/close_conversation (las credenciales ' +
      `reales no se exponen). Países soportados: ${SUPPORTED_PAIS_ISO_LIST.join(', ')}.`,
    inputSchema: {
      documento: z.string().describe('Número de documento de identidad de la consultora (DOCIDENTIDAD de Snowflake)'),
      paisIso: z
        .string()
        .describe(
          `Código de país ISO de 2 letras (CODPAIS). Soportados: ${SUPPORTED_PAIS_ISO_LIST.join(', ')}.`
        )
    }
  },
  async ({ documento, paisIso }) => {
    const formData = await fetchConsultoraFormData({ codigoUsuario: documento, paisIso });
    const authToken = await doLogin(formData);
    const { userId, caseId } = await getOrCreateCase(authToken);

    const sessionId = newSessionId();
    sessions.set(sessionId, { authToken, caseId, userId });

    return {
      content: [
        {
          type: 'text',
          text: JSON.stringify({ sessionId, userId, caseId }, null, 2)
        }
      ]
    };
  }
);

mcp.registerTool(
  'send_message',
  {
    title: 'Enviar un mensaje a ISA y esperar la respuesta',
    description:
      'Envía un mensaje dentro de una sesión ya iniciada con start_conversation y espera (con polling) la ' +
      'respuesta de ISA para ese turno.',
    inputSchema: {
      sessionId: z.string().describe('sessionId devuelto por start_conversation'),
      message: z.string().describe('Mensaje a enviar como si fuera la consultora')
    }
  },
  async ({ sessionId, message }) => {
    const session = sessions.get(sessionId);
    if (!session) {
      throw new Error(`sessionId desconocido o expirado: ${sessionId}. Llama start_conversation primero.`);
    }

    const result = await sendMessageAndWait(session.authToken, session.caseId, message);

    return {
      content: [
        {
          type: 'text',
          text: JSON.stringify(
            {
              message: result?.message,
              chainOfThought: result?.chainOfThought ?? null
            },
            null,
            2
          )
        }
      ]
    };
  }
);

mcp.registerTool(
  'close_conversation',
  {
    title: 'Cerrar el caso de conversación con ISA',
    description: 'Cierra el caso abierto por start_conversation y libera la sesión en memoria.',
    inputSchema: {
      sessionId: z.string().describe('sessionId devuelto por start_conversation')
    }
  },
  async ({ sessionId }) => {
    const session = sessions.get(sessionId);
    if (!session) {
      throw new Error(`sessionId desconocido o expirado: ${sessionId}.`);
    }

    const result = await closeCase(session.authToken, session.caseId, session.userId);
    sessions.delete(sessionId);

    return {
      content: [{ type: 'text', text: JSON.stringify({ closed: true, result }, null, 2) }]
    };
  }
);

const transport = new StdioServerTransport();
await mcp.connect(transport);
