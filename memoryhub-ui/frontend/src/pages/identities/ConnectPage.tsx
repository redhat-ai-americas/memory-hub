import React, { useMemo, useState } from 'react';
import { connectApi } from '@/api/connect';
import { copyText, ErrorState, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';

const FORMATS = [
  { value: 'claude-code', label: 'Claude Code' },
  { value: 'agents-md', label: 'AGENTS.md host' },
  { value: 'system-prompt', label: 'System prompt' },
] as const;

/** Setup commands use the deployment's public endpoints; secrets stay on the host. */
const ConnectPage: React.FC = () => {
  const toast = useToast();
  const { data, error, loading, reload } = useApi(connectApi.info, []);
  const [format, setFormat] = useState<string>('claude-code');
  const [project, setProject] = useState('');
  const commands = useMemo(() => data ? [
    `memoryhub login --url ${data.mcp_url} --auth-url ${data.auth_url} --client-id <your-agent-client-id>`,
    `memoryhub config init --format ${format}${project ? ` --project ${project}` : ''}`,
  ].join('\n') : '', [data, format, project]);
  return <div className="body">
    {error && !data ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <div className="card"><SkLines lines={5} /></div> : data && <>
      <section className="card">
        <h2 data-h="3">Connect an agent</h2>
        <p>Use this deployment’s public endpoints. Sign in and store credentials on the agent host; the dashboard does not collect them.</p>
        <dl className="kv wide">
          <dt>MCP endpoint</dt><dd className="mono">{data.mcp_url}</dd>
          <dt>Authentication</dt><dd className="mono">{data.auth_url}</dd>
          <dt>Tenant</dt><dd>{data.tenant}</dd>
          <dt>Linked agents</dt><dd>{data.agents.length ? data.agents.join(', ') : 'None yet — register or link an agent first.'}</dd>
        </dl>
      </section>
      <section className="card">
        <h2 data-h="3">Setup commands</h2>
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
          <label>Host format <select className="in auto" value={format} onChange={(e) => setFormat(e.target.value)}>
            {FORMATS.map((item) => <option value={item.value} key={item.value}>{item.label}</option>)}
          </select></label>
          <label>Project <select className="in auto" value={project} onChange={(e) => setProject(e.target.value)}>
            <option value="">Personal scope only</option>
            {data.projects.map((name) => <option value={name} key={name}>{name}</option>)}
          </select></label>
        </div>
        <pre style={{ whiteSpace: 'pre-wrap', marginTop: 16 }}>{commands}</pre>
        <button className="btn bs" type="button" onClick={async () => toast((await copyText(commands)) ? 'Commands copied.' : 'Could not copy commands.')}>Copy commands</button>
        <p className="hint">The login command prompts for your client secret on your machine. Generated instructions and hooks depend on the selected host format.</p>
      </section>
    </>}
  </div>;
};

export default ConnectPage;
