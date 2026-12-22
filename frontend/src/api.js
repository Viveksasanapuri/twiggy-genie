const RAW_API_URL = import.meta.env.VITE_API_URL;

export const API_URL = (RAW_API_URL && RAW_API_URL.trim()
  ? RAW_API_URL.trim()
  : 'http://localhost:8000'
).replace(/\/+$/, '');

function friendlyNetworkError(err) {
  const msg = String(err?.message || err || '');
  if (msg.toLowerCase().includes('failed to fetch') || msg.toLowerCase().includes('networkerror')) {
    return `Unable to reach the Commerce API at ${API_URL}. Check that the backend is running and CORS allows this origin.`;
  }
  return msg || 'Unexpected request error';
}

export async function apiRequest(path, { method = 'GET', token = '', body = undefined } = {}) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers['Authorization'] = `Bearer ${token}`;

  let resp;
  try {
    resp = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (err) {
    throw new Error(friendlyNetworkError(err));
  }

  let data = null;
  const contentType = resp.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    data = await resp.json().catch(() => null);
  } else {
    const text = await resp.text().catch(() => '');
    data = text ? { detail: text } : null;
  }

  if (!resp.ok) {
    const detail =
      typeof data?.detail === 'string'
        ? data.detail
        : Array.isArray(data?.detail)
          ? data.detail.map((d) => d.msg).join(', ')
          : `Request failed (${resp.status})`;
    const error = new Error(detail);
    error.status = resp.status;
    throw error;
  }
  return data;
}

export const twiggyApi = {
  health: () => apiRequest('/health'),
  createTestUser: (profile) => apiRequest('/api/eval/token', { method: 'POST', body: profile }),
  getProfile: (token) => apiRequest('/api/profile', { token }),
  updateProfile: (token, data) => apiRequest('/api/profile', { method: 'PUT', token, body: data }),
  searchRestaurants: (token, params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
    });
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return apiRequest(`/api/restaurants/search${suffix}`, { token });
  },
  getMenu: (token, restaurantId) => apiRequest(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu`, { token }),
  getCart: (token) => apiRequest('/api/cart', { token }),
  addToCart: (token, dishId, quantity = 1) =>
    apiRequest('/api/cart/items', { method: 'POST', token, body: { dish_id: dishId, quantity } }),
  updateCartItem: (token, dishId, quantity) =>
    apiRequest(`/api/cart/items/${encodeURIComponent(dishId)}`, { method: 'PATCH', token, body: { quantity } }),
  removeCartItem: (token, dishId) =>
    apiRequest(`/api/cart/items/${encodeURIComponent(dishId)}`, { method: 'DELETE', token }),
  clearCart: (token) => apiRequest('/api/cart', { method: 'DELETE', token }),
  previewOrder: (token) => apiRequest('/api/orders/preview', { method: 'POST', token, body: {} }),
  placeOrder: (token, confirmationId, highValueConfirmed = false) =>
    apiRequest('/api/orders', {
      method: 'POST',
      token,
      body: { confirmation_id: confirmationId, high_value_confirmed: highValueConfirmed },
    }),
  trackOrder: (token, orderId) => apiRequest(`/api/orders/${encodeURIComponent(orderId)}`, { token }),
  cancelOrder: (token, orderId) =>
    apiRequest(`/api/orders/${encodeURIComponent(orderId)}/cancel`, { method: 'POST', token, body: {} }),
  chat: (token, message, opts = {}) =>
    apiRequest('/api/chat', {
      method: 'POST',
      token,
      body: {
        message,
        pending_confirmation_id: opts.pendingConfirmationId || null,
        high_value_confirmed: Boolean(opts.highValueConfirmed),
      },
    }),
};
