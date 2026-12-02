/** Dashboard access is assigned by OpenShift RBAC; profiles hold local status. */
export interface AccountRow {
  id: string | null;
  username: string;
  role: 'admin' | 'user' | null;
  status: 'active' | 'disabled' | 'not_signed_in';
  role_source: 'direct' | 'external' | 'profile' | 'lists';
  last_sign_in: null;
}

export interface AccountsResponse {
  items: AccountRow[];
  group_grants: { group: string; role: 'admin' | 'user' }[];
  note: string;
}

export interface AccountPolicy {
  signup_mode: 'rbac' | 'lists';
  admin_personal_content: 'never';
  group_membership_managed_by: 'openshift';
}
