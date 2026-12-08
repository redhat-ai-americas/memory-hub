import React, { useMemo, useState } from 'react';
import { connectApi } from '@/api/connect';
import { copyText, ErrorState, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';

/** Setup commands use the deployment's public endpoints; secrets stay on the host. */
const ConnectPage: React.FC = () => {
  const toast = useToast();
  const { data, error, loading, reload } = useApi(connectApi.info, []);
  const [selectedFormat, setFormat] = useState<string>('');
  const [project, setProject] = useState('');
  const format = data?.formats.some((item) => item.value === selectedFormat)
    ? selectedFormat : (data?.formats[0]?.value ?? '');
  const commands = useMemo(() => data && format ? [
    `memoryhub login --url ${data.mcp_url} --auth-url ${data.auth_url} --client-id <your-agent-client-id>`,
    `memoryhub config init --format ${format}${project ? ` --project ${project}` : ''}`,
  ].join('\n') : '', [data, format, project]);
  return <div className="body">
    {error && !data ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <div className="card"><SkLines lines={5} /></div> : data && <>
      <section className="card" aria-label="Supported hosts">
        <h2 data-h="3">Supported hosts</h2>
        <p className="sm muted">These formats have generated setup instructions. A successful connection still needs verification on the agent host.</p>
        <div className="scroll"><table className="tbl mid"><thead><tr><th>Host</th><th>Setup format</th><th>Status</th></tr></thead>
          <tbody>{data.formats.map((item) => <tr key={item.value}>
            <td>{item.label}</td><td className="mono">{item.value}</td><td>{item.host_checks_available ? 'Host check available' : 'Instructions available · host check not run'}</td>
          </tr>)}</tbody></table></div>
      </section>
      <section className="card">
        <h2 data-h="3">This MemoryHub</h2>
        <p>Use this deployment’s public endpoints. Sign in and store credentials on the agent host; the dashboard does not collect them.</p>
        <dl className="kv wide">
          <dt>MCP endpoint</dt><dd className="mono">{data.mcp_url}</dd>
          <dt>Authentication</dt><dd className="mono">{data.auth_url}</dd>
          <dt>Tenant</dt><dd>{data.tenant}</dd>
          <dt>Linked agents</dt><dd>{data.agents.length ? data.agents.join(', ') : 'None yet — register or link an agent first.'}</dd>
        </dl>
      </section>
      <section className="card">
        <h2 data-h="3">Set up</h2>
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
          <label>Host format <select className="in auto" value={format} onChange={(e) => setFormat(e.target.value)} disabled={data.formats.length === 0}>
            {data.formats.map((item) => <option value={item.value} key={item.value}>{item.label}</option>)}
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
      <div className="grid-2-1">
        <section className="card">
          <h2 data-h="3">Agent identity</h2>
          <p className="sm">{data.agents.length ? `${data.agents.length} agent${data.agents.length === 1 ? '' : 's'} linked to you.` : 'Register or link an agent before running setup.'}</p>
          <a className="sm" href={buildHash('/identities', { view: 'agents' })}>Manage my agents and API keys</a>
        </section>
        <section className="card">
          <h2 data-h="3">What gets remembered</h2>
          <p className="sm">Your agent can use your personal memories. Project memories require that agent's own project membership. Your never-store preferences apply to new writes.</p>
          <a className="sm" href={buildHash('/preferences')}>Review preferences and privacy</a>
        </section>
      </div>
    </>}
  </div>;
};

export default ConnectPage;
