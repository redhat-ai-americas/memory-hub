import React from 'react';
import { useApp } from '@/components/Shell';
import PersonOverview from './overview/PersonOverview';
import TenantOverview from './overview/TenantOverview';

const Overview: React.FC = () => {
  const { role } = useApp();
  return role === 'admin' ? <TenantOverview /> : <PersonOverview />;
};

export default Overview;
