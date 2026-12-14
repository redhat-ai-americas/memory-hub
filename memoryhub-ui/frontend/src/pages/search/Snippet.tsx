import React, { useState } from 'react';
import { copyText, Seg, useToast } from '@/components/ui';
import type { SearchSnippet } from '@/types/search';

/** The equivalent agent call, written by the BFF from the options that differ from search_memory's defaults. */
export const SnippetCard: React.FC<{ snippet: SearchSnippet }> = ({ snippet }) => {
  const toast = useToast();
  const [kind, setKind] = useState<'mcp' | 'sdk'>('mcp');
  const code = kind === 'mcp' ? snippet.mcp : snippet.sdk;
  return (
    <div className="card">
      <div className="ch">
        <h2 data-h="3">Equivalent call</h2>
        <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <Seg
            label="Snippet"
            value={kind}
            onChange={setKind}
            options={[
              { value: 'mcp', label: 'MCP' },
              { value: 'sdk', label: 'SDK' },
            ]}
          />
          <button
            type="button"
            className="btn bl sm"
            onClick={async () => toast((await copyText(code)) ? `${kind.toUpperCase()} call copied.` : 'Copy failed — select the text instead.', 'ok')}
          >
            Copy
          </button>
        </span>
      </div>
      <pre className="dark">{code}</pre>
      {kind === 'sdk' && snippet.sdk_unsupported.length > 0 && (
        <p className="hint" style={{ margin: '8px 0 0' }}>
          The SDK does not accept {snippet.sdk_unsupported.join(', ')}; use the MCP call to reproduce this search exactly.
        </p>
      )}
      <p className="hint" style={{ margin: '8px 0 0' }}>
        Results here are ordered by score (raw_results=True). Agents get cache-stable ordering unless they ask for raw results.
      </p>
    </div>
  );
};
