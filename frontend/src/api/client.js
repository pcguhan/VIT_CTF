let csrfToken;

export function setCsrfToken(token) {
  csrfToken = token;
}

async function request(path, options = {}) {
  const headers = { Accept: 'application/json', ...options.headers };
  if (options.method === 'POST') headers['X-CSRF-Token'] = csrfToken;
  const response = await fetch(path, { ...options, headers });
  const isJson = response.headers.get('Content-Type')?.includes('application/json');
  const data = isJson ? await response.json() : null;
  if (!response.ok || data?.success === false || !isJson) {
    const error = new Error(data?.message || data?.error || 'The request could not be completed.');
    error.status = response.status;
    error.retryAfter = data?.retry_after;
    throw error;
  }
  return data;
}

export const apiClient = {
  get: request,
  post(path, data = {}, options = {}) {
    return request(path, {
      method: 'POST',
      ...options,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
  },
  postForm(path, body) {
    return request(path, { method: 'POST', body, headers: { 'X-Requested-With': 'XMLHttpRequest' } });
  },
  submitFlag(path, flag) {
    return request(path, { method: 'POST', body: new URLSearchParams({ flag }) });
  },
};
