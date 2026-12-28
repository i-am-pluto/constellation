import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { CallToolRequestSchema, ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js';
import { TOOLS } from './core/tool-specs.ts';
import { runTool } from './core/tools.ts';

/** Serves the tools over stdio. Nothing but protocol may go to stdout. */
export async function serveMcp(env: NodeJS.ProcessEnv): Promise<void> {
  const server = new Server({ name: 'cstl', version: '0.1.0' }, { capabilities: { tools: {} } });
  server.setRequestHandler(ListToolsRequestSchema, () => ({
    tools: TOOLS.map(({ name, description, params }) => ({
      name,
      description,
      inputSchema: {
        type: 'object' as const,
        properties: Object.fromEntries(Object.entries(params)
          .map(([key, p]) => [key, { type: 'string', description: p.description }])),
        required: Object.keys(params).filter(key => params[key].required),
      },
    })),
  }));
  server.setRequestHandler(CallToolRequestSchema, ({ params }) => {
    try {
      const args = (params.arguments ?? {}) as Record<string, string>;
      const result = runTool(params.name, args, { cwd: process.cwd(), env });
      return { content: [{ type: 'text' as const, text: JSON.stringify(result) }] };
    } catch (e) {
      return { content: [{ type: 'text' as const, text: (e as Error).message }], isError: true };
    }
  });
  await server.connect(new StdioServerTransport());
}
