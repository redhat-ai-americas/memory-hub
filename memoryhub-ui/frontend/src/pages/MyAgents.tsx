import React from 'react';
import { Hub } from '@/components/Shell';
import { type HashRoute } from '@/hooks/useHashRoute';
import Clients from './Clients';
import Identities from './Identities';
import ConnectPage from './identities/ConnectPage';
import VerifyPage from './identities/VerifyPage';

/** User menu item "My agents & API keys": your agents and their OAuth clients. */
const MyAgents: React.FC<{ route: HashRoute }> = ({ route }) => (
  <Hub
    title={route.params.get('view') === 'connect' ? 'Connect an agent' : route.params.get('view') === 'verify' ? 'Connection check' : 'My agents & API keys'}
    description={route.params.get('view') === 'connect'
      ? 'Point your agent host at this MemoryHub. Setup runs on your machine; the dashboard never creates or stores your secrets.'
      : route.params.get('view') === 'verify'
        ? 'Check the deployment and your access. Host tool discovery and cross-session recall require a check on the agent host.'
        : 'The agents registered to you and the credentials they use to reach MemoryHub. Agents use their own client scopes and project memberships. You manage their credentials and can read their personal memories.'}
    route={route}
    fallback="agents"
    views={[
      { value: 'agents', label: 'My agents', render: () => <Identities route={route} /> },
      { value: 'keys', label: 'API keys & OAuth clients', render: () => <Clients route={route} /> },
      { value: 'connect', label: 'Connect', render: () => <ConnectPage /> },
      { value: 'verify', label: 'Connection check', render: () => <VerifyPage /> },
    ]}
  />
);

export default MyAgents;
