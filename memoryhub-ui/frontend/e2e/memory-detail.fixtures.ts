import type { BffFixture, Role } from './fixtures';
import { memoryPage } from './memories.fixtures';

/** Common memory detail calls also made by the dashboard smoke tests. */
export default function memoryDetailFixture(role: Role): BffFixture {
  const page = memoryPage(role, 'live');
  return {
    routes: page.routes.filter(([, route]) => route.test('/api/memory/11111111-1111-4111-8111-111111111111/access-log')
      || route.test('/api/memory/11111111-1111-4111-8111-111111111111/usage')
      || route.test('/api/memory/11111111-1111-4111-8111-111111111111/source')),
    respond: page.respond,
  };
}
