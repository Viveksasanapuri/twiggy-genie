import React, { useEffect, useState, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import {
  ShoppingBag,
  Send,
  Utensils,
  ShieldCheck,
  Trash2,
  Plus,
  Minus,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Flame,
  Star,
  RefreshCw,
} from 'lucide-react';
import { twiggyApi, API_URL } from './api.js';
import './style.css';

const SUGGESTED_PROMPTS = [
  'Find vegetarian restaurants near me',
  'Spicy veg food under ₹300',
  'Find food without peanuts',
  'Show me highly rated biryani',
  'Show my cart',
  'Preview my order',
];

const EMPTY_CART = {
  items: [],
  subtotal: 0,
  tax: 0,
  delivery_fee: 0,
  total: 0,
  item_count: 0,
  exceeds_high_value_threshold: false,
  warnings: [],
};

function App() {
  const [token, setToken] = useState(localStorage.getItem('twiggy-token') || '');
  const [apiStatus, setApiStatus] = useState('checking'); // checking | online | offline
  const [msg, setMsg] = useState('');
  const [chat, setChat] = useState([
    {
      role: 'assistant',
      text: "Hi! I'm Genie. Tell me what you're craving — your diet, allergens, spice level, or budget — and I'll find safe options before adding anything.",
    },
  ]);
  const [cart, setCart] = useState(EMPTY_CART);
  const [trace, setTrace] = useState([]);
  const [profile, setProfile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [errorBanner, setErrorBanner] = useState('');
  const [pendingPreview, setPendingPreview] = useState(null);
  const [activeOrder, setActiveOrder] = useState(null);

  // Editable test profile form state
  const [formDiet, setFormDiet] = useState('veg');
  const [formCity, setFormCity] = useState('Hyderabad');
  const [formBudget, setFormBudget] = useState(500);
  const [formAllergens, setFormAllergens] = useState('peanuts');
  const [formAddress, setFormAddress] = useState('Hitech City, Hyderabad');
  const [showProfileForm, setShowProfileForm] = useState(false);

  const messagesEndRef = useRef(null);

  useEffect(() => {
    let alive = true;
    async function checkHealth() {
      try {
        await twiggyApi.health();
        if (alive) setApiStatus('online');
      } catch {
        if (alive) setApiStatus('offline');
      }
    }
    checkHealth();
    const id = setInterval(checkHealth, 30000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chat, busy]);

  async function refreshSession(activeToken = token) {
    if (!activeToken) return;
    try {
      const [c, p] = await Promise.all([
        twiggyApi.getCart(activeToken),
        twiggyApi.getProfile(activeToken),
      ]);
      setCart(c);
      setProfile(p);
      setFormDiet(p.diet);
      setFormCity(p.city);
      setFormBudget(p.budget);
      setFormAllergens((p.allergens || []).join(', '));
      setFormAddress(p.address || '');
      setErrorBanner('');
    } catch (err) {
      if (err.status === 401) {
        localStorage.removeItem('twiggy-token');
        setToken('');
        setProfile(null);
        setCart(EMPTY_CART);
        setErrorBanner('Session expired or invalid. Please create a new test user.');
      } else {
        setErrorBanner(err.message);
      }
    }
  }

  useEffect(() => {
    if (token) refreshSession(token);
  }, [token]);

  function pushAssistant(payload) {
    setChat((prev) => [...prev, { role: 'assistant', ...payload }]);
  }

  function mergeTrace(newCalls = []) {
    if (!newCalls.length) return;
    setTrace((prev) => [...newCalls, ...prev].slice(0, 12));
  }

  async function createTestUser() {
    setBusy(true);
    setErrorBanner('');
    try {
      const allergens = formAllergens
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
      const data = await twiggyApi.createTestUser({
        diet: formDiet,
        city: formCity.trim() || 'Hyderabad',
        budget: Number(formBudget) || 500,
        allergens,
        address: formAddress.trim(),
      });
      localStorage.setItem('twiggy-token', data.token);
      setToken(data.token);
      setProfile(data.profile);
      setShowProfileForm(false);
      pushAssistant({
        text: `Test user connected (${data.profile.diet} · ${data.profile.city} · budget ₹${data.profile.budget}${
          data.profile.allergens?.length ? ` · avoiding ${data.profile.allergens.join(', ')}` : ''
        }). Try asking for food recommendations!`,
      });
      setApiStatus('online');
    } catch (err) {
      setErrorBanner(err.message);
      setApiStatus('offline');
    } finally {
      setBusy(false);
    }
  }

  async function saveProfileUpdates() {
    if (!token) return;
    setBusy(true);
    setErrorBanner('');
    try {
      const allergens = formAllergens
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
      const updated = await twiggyApi.updateProfile(token, {
        diet: formDiet,
        city: formCity.trim() || 'Hyderabad',
        budget: Number(formBudget) || 500,
        allergens,
        address: formAddress.trim(),
      });
      setProfile(updated);
      setShowProfileForm(false);
      pushAssistant({
        text: `Profile updated: ${updated.diet} in ${updated.city}, budget ₹${updated.budget}${
          updated.allergens?.length ? `, avoiding ${updated.allergens.join(', ')}` : ''
        }.`,
      });
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function sendMessage(overrideText) {
    const text = (overrideText ?? msg).trim();
    if (!text) return;
    if (!token) {
      setErrorBanner('Create a test user in the profile panel first so Genie can enforce your diet and allergens.');
      return;
    }
    setMsg('');
    setErrorBanner('');
    setChat((prev) => [...prev, { role: 'user', text }]);
    setBusy(true);
    try {
      const d = await twiggyApi.chat(token, text, {
        pendingConfirmationId: pendingPreview?.confirmation_id,
      });
      if (d.cart) setCart(d.cart);
      if (d.tool_calls?.length) mergeTrace(d.tool_calls);
      if (d.preview) setPendingPreview(d.preview);
      if (d.order) {
        setActiveOrder(d.order);
        if (d.order.status === 'PLACED') setPendingPreview(null);
      }
      pushAssistant({
        text: d.reply,
        dishes: d.dishes || null,
        preview: d.preview || null,
        order: d.order || null,
      });
    } catch (err) {
      setErrorBanner(err.message);
      pushAssistant({ text: `Sorry, something went wrong: ${err.message}` });
    } finally {
      setBusy(false);
    }
  }

  async function addDish(dishId, quantity = 1) {
    if (!token) return;
    setBusy(true);
    setErrorBanner('');
    const t0 = performance.now();
    try {
      const c = await twiggyApi.addToCart(token, dishId, quantity);
      setCart(c);
      setPendingPreview(null);
      mergeTrace([
        {
          tool: 'add_to_cart',
          input: { dish_id: dishId, quantity },
          status: 'ok',
          summary: `Cart total ₹${c.total.toFixed(2)}`,
          latency_ms: Math.round(performance.now() - t0),
        },
      ]);
      pushAssistant({ text: `Added to your cart (${c.item_count} item(s), total ₹${c.total.toFixed(2)}). Click "Preview order" when you're ready.` });
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function changeQty(dishId, nextQty) {
    if (!token) return;
    setBusy(true);
    setErrorBanner('');
    try {
      const c = await twiggyApi.updateCartItem(token, dishId, nextQty);
      setCart(c);
      setPendingPreview(null);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function removeItem(dishId) {
    if (!token) return;
    setBusy(true);
    setErrorBanner('');
    try {
      const c = await twiggyApi.removeCartItem(token, dishId);
      setCart(c);
      setPendingPreview(null);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function previewOrder() {
    if (!token) return;
    setBusy(true);
    setErrorBanner('');
    const t0 = performance.now();
    try {
      const p = await twiggyApi.previewOrder(token);
      setPendingPreview(p);
      mergeTrace([
        {
          tool: 'preview_order',
          input: {},
          status: 'ok',
          summary: `Preview ₹${p.total.toFixed(2)}`,
          latency_ms: Math.round(performance.now() - t0),
        },
      ]);
      pushAssistant({
        text: 'Please review your order preview below. Nothing will be placed until you explicitly confirm.',
        preview: p,
      });
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function confirmOrder(previewObj, highValueConfirmed = false) {
    if (!token || !previewObj?.confirmation_id) return;
    setBusy(true);
    setErrorBanner('');
    const t0 = performance.now();
    try {
      const o = await twiggyApi.placeOrder(token, previewObj.confirmation_id, highValueConfirmed);
      setActiveOrder(o);
      setPendingPreview(null);
      setCart(EMPTY_CART);
      mergeTrace([
        {
          tool: 'place_order',
          input: { confirmation_id: `${previewObj.confirmation_id.slice(0, 8)}…`, high_value_confirmed: highValueConfirmed },
          status: 'ok',
          summary: `Placed ${o.order_id}`,
          latency_ms: Math.round(performance.now() - t0),
        },
      ]);
      pushAssistant({
        text: `Order confirmed and placed! Your order ID is ${o.order_id}.`,
        order: o,
      });
    } catch (err) {
      setErrorBanner(err.message);
      pushAssistant({ text: err.message });
    } finally {
      setBusy(false);
    }
  }

  async function refreshOrderStatus(orderId) {
    if (!token || !orderId) return;
    setBusy(true);
    const t0 = performance.now();
    try {
      const o = await twiggyApi.trackOrder(token, orderId);
      setActiveOrder(o);
      mergeTrace([
        {
          tool: 'track_order',
          input: { order_id: orderId },
          status: 'ok',
          summary: `Status: ${o.status}`,
          latency_ms: Math.round(performance.now() - t0),
        },
      ]);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function cancelOrder(orderId) {
    if (!token || !orderId) return;
    setBusy(true);
    setErrorBanner('');
    const t0 = performance.now();
    try {
      const o = await twiggyApi.cancelOrder(token, orderId);
      setActiveOrder(o);
      mergeTrace([
        {
          tool: 'cancel_order',
          input: { order_id: orderId },
          status: 'ok',
          summary: `Cancelled ${orderId}`,
          latency_ms: Math.round(performance.now() - t0),
        },
      ]);
      pushAssistant({ text: `Order ${orderId} has been cancelled.`, order: o });
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  }

  function disconnect() {
    localStorage.removeItem('twiggy-token');
    setToken('');
    setProfile(null);
    setCart(EMPTY_CART);
    setPendingPreview(null);
    setActiveOrder(null);
    setTrace([]);
  }

  return (
    <div className="app">
      <header>
        <div className="brand">
          <span className="logo">
            <Utensils size={20} />
          </span>
          <div>
            <b>Twiggy Genie</b>
            <small>Your AI food companion</small>
          </div>
        </div>
        <div className={`status ${apiStatus}`} title={`API: ${API_URL}`}>
          <i />
          {apiStatus === 'online' ? 'Commerce API connected' : apiStatus === 'offline' ? 'API unreachable' : 'Checking API…'}
        </div>
      </header>

      {errorBanner && (
        <div className="error-banner" role="alert">
          <AlertTriangle size={15} />
          <span>{errorBanner}</span>
          <button onClick={() => setErrorBanner('')}>Dismiss</button>
        </div>
      )}

      <main>
        <section className="chat">
          <div className="intro">
            <span className="eyebrow">GOOD FOOD. SMART CHOICES.</span>
            <h1>What are you craving?</h1>
            <p>Tell Genie your diet, allergens, spice level, budget, or ask to preview and track your order.</p>
            <div className="chips">
              {SUGGESTED_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  className="chip"
                  disabled={busy}
                  onClick={() => sendMessage(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>

          <div className="messages">
            {chat.map((m, i) => (
              <div className={`message ${m.role}`} key={i}>
                <div className="bubble">
                  <div className="bubble-text">{m.text}</div>

                  {m.dishes?.length > 0 && (
                    <div className="dish-grid">
                      {m.dishes.map((d) => (
                        <div className="dish-card" key={d.dish_id}>
                          <div className="dish-head">
                            <span className={`diet-dot ${d.is_veg ? 'veg' : 'nonveg'}`} title={d.is_veg ? 'Vegetarian' : 'Non-vegetarian'} />
                            <b>{d.name}</b>
                            <strong className="price">₹{d.price}</strong>
                          </div>
                          <small className="rest-meta">
                            {d.restaurant} · <Star size={11} className="inline-icon" /> {d.rating} · <Clock size={11} className="inline-icon" /> {d.eta_minutes}m · {d.price_range}
                          </small>
                          <div className="dish-tags">
                            {d.is_vegan && <span className="tag vegan">Vegan</span>}
                            {d.jain_friendly && <span className="tag jain">Jain</span>}
                            <span className="tag spice">
                              <Flame size={10} /> {d.spice_level}/5
                            </span>
                            {!d.allergens_known ? (
                              <span className="tag warn">Allergens unknown</span>
                            ) : d.allergens?.length > 0 ? (
                              <span className="tag neutral">Contains: {d.allergens.join(', ')}</span>
                            ) : (
                              <span className="tag safe">No listed allergens</span>
                            )}
                          </div>
                          <button
                            className="add"
                            disabled={busy || !d.available}
                            onClick={() => addDish(d.dish_id, 1)}
                          >
                            {d.available ? '+ Add to cart' : 'Unavailable'}
                          </button>
                        </div>
                      ))}
                    </div>
                  )}

                  {m.preview && (
                    <div className="order-card preview-card">
                      <div className="card-title">
                        <ShieldCheck size={16} /> Order Preview
                      </div>
                      {m.preview.items.map((it) => (
                        <div className="line" key={it.dish_id}>
                          <span>{it.quantity}× {it.name}</span>
                          <span>₹{it.line_total.toFixed(2)}</span>
                        </div>
                      ))}
                      <div className="divider" />
                      <div className="line muted-line"><span>Subtotal</span><span>₹{m.preview.subtotal.toFixed(2)}</span></div>
                      <div className="line muted-line"><span>GST (5%)</span><span>₹{m.preview.tax.toFixed(2)}</span></div>
                      <div className="line muted-line"><span>Delivery fee</span><span>₹{m.preview.delivery_fee.toFixed(2)}</span></div>
                      <div className="line total-line"><span>Total payable</span><b>₹{m.preview.total.toFixed(2)}</b></div>
                      {m.preview.warnings?.map((w, wi) => (
                        <div className="warn-box" key={wi}><AlertTriangle size={13} /> {w}</div>
                      ))}
                      <small className="conf-id">Confirmation ID: {m.preview.confirmation_id.slice(0, 14)}… (expires in 5m)</small>
                      {pendingPreview?.confirmation_id === m.preview.confirmation_id && (
                        m.preview.requires_high_value_confirmation ? (
                          <button
                            className="confirm-btn high-value"
                            disabled={busy}
                            onClick={() => confirmOrder(m.preview, true)}
                          >
                            I approve order over ₹2,000 — Place Order
                          </button>
                        ) : (
                          <button
                            className="confirm-btn"
                            disabled={busy}
                            onClick={() => confirmOrder(m.preview, false)}
                          >
                            Confirm &amp; Place Order
                          </button>
                        )
                      )}
                    </div>
                  )}

                  {m.order && (
                    <div className="order-card status-card">
                      <div className="card-title">
                        <CheckCircle2 size={16} /> Order {m.order.order_id}
                      </div>
                      <div className="line">
                        <span>Status</span>
                        <span className={`status-pill ${m.order.status.toLowerCase()}`}>{m.order.status}</span>
                      </div>
                      <div className="line">
                        <span>Total</span>
                        <b>₹{Number(m.order.total).toFixed(2)}</b>
                      </div>
                      <div className="card-actions">
                        <button className="secondary" disabled={busy} onClick={() => refreshOrderStatus(m.order.order_id)}>
                          <RefreshCw size={12} /> Refresh status
                        </button>
                        {(m.order.status === 'PLACED' || m.order.status === 'ACCEPTED') && (
                          <button className="danger-btn" disabled={busy} onClick={() => cancelOrder(m.order.order_id)}>
                            Cancel order
                          </button>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            ))}
            {busy && <div className="typing">Genie is thinking…</div>}
            <div ref={messagesEndRef} />
          </div>

          <div className="composer">
            <input
              value={msg}
              onChange={(e) => setMsg(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && sendMessage()}
              placeholder={token ? 'e.g. Spicy veg food under ₹300…' : 'Create a test user first to chat…'}
            />
            <button onClick={() => sendMessage()} disabled={busy || !token} aria-label="Send message">
              <Send size={18} />
            </button>
          </div>
          <div className="hint">
            <ShieldCheck size={14} /> Diet, allergen, ₹2,000 threshold, and explicit confirmation checks are enforced by the Commerce API.
          </div>
        </section>

        <aside>
          <div className="panel">
            <div className="panel-head">
              <div>
                <span className="eyebrow">YOUR ORDER</span>
                <h2><ShoppingBag size={20} /> Live cart</h2>
              </div>
              <span className="count">{cart.item_count || 0}</span>
            </div>

            {cart.items?.length ? (
              <>
                {cart.items.map((x) => (
                  <div className="cart-item" key={x.dish_id}>
                    <div>
                      <b>{x.name}</b>
                      <small>{x.restaurant} · ₹{x.unit_price} each</small>
                      <div className="qty-controls">
                        <button onClick={() => changeQty(x.dish_id, x.quantity - 1)} disabled={busy} aria-label="Decrease quantity">
                          <Minus size={12} />
                        </button>
                        <span>{x.quantity}</span>
                        <button onClick={() => changeQty(x.dish_id, x.quantity + 1)} disabled={busy} aria-label="Increase quantity">
                          <Plus size={12} />
                        </button>
                        <button className="remove-btn" onClick={() => removeItem(x.dish_id)} disabled={busy} aria-label="Remove item">
                          <Trash2 size={12} />
                        </button>
                      </div>
                    </div>
                    <strong>₹{x.line_total.toFixed(2)}</strong>
                  </div>
                ))}
                <div className="totals-block">
                  <div className="line muted-line"><span>Subtotal</span><span>₹{Number(cart.subtotal || 0).toFixed(2)}</span></div>
                  <div className="line muted-line"><span>GST (5%)</span><span>₹{Number(cart.tax || 0).toFixed(2)}</span></div>
                  <div className="line muted-line"><span>Delivery</span><span>{cart.delivery_fee === 0 ? 'Free' : `₹${Number(cart.delivery_fee || 0).toFixed(2)}`}</span></div>
                  <div className="total"><span>Total</span><b>₹{Number(cart.total || 0).toFixed(2)}</b></div>
                </div>
                {cart.exceeds_high_value_threshold && (
                  <div className="warn-box"><AlertTriangle size={13} /> Exceeds ₹2,000 — extra confirmation required</div>
                )}
              </>
            ) : (
              <div className="empty">
                <ShoppingBag size={28} />
                <b>Your cart is empty</b>
                <small>Discover something delicious.</small>
              </div>
            )}

            <button className="preview" onClick={previewOrder} disabled={busy || !cart.items?.length}>
              Preview order <span>→</span>
            </button>
            <p className="secure"><ShieldCheck size={14} /> Nothing is ordered until you confirm.</p>
          </div>

          {activeOrder && (
            <div className="panel active-order">
              <span className="eyebrow">LATEST ORDER</span>
              <div className="order-mini-head">
                <b>{activeOrder.order_id}</b>
                <span className={`status-pill ${activeOrder.status.toLowerCase()}`}>{activeOrder.status}</span>
              </div>
              <small className="muted">Total ₹{Number(activeOrder.total).toFixed(2)}</small>
              <div className="card-actions">
                <button className="secondary" disabled={busy} onClick={() => refreshOrderStatus(activeOrder.order_id)}>
                  Track
                </button>
                {(activeOrder.status === 'PLACED' || activeOrder.status === 'ACCEPTED') && (
                  <button className="danger-btn" disabled={busy} onClick={() => cancelOrder(activeOrder.order_id)}>
                    Cancel
                  </button>
                )}
              </div>
            </div>
          )}

          <div className="panel trace">
            <span className="eyebrow">AGENT ACTIVITY</span>
            <h3>MCP tool call trace</h3>
            {trace.length ? (
              trace.map((t, i) => (
                <div className="trace-item" key={i}>
                  <span className={`dot ${t.status === 'ok' ? 'ok' : 'err'}`} />
                  <div className="trace-body">
                    <div className="trace-row">
                      <b>{t.tool}</b>
                      {t.latency_ms !== undefined && <span className="lat">{t.latency_ms}ms</span>}
                    </div>
                    <small>{t.summary || (Array.isArray(t.result) ? `${t.result.length} results` : 'Completed')}</small>
                    {t.input && Object.keys(t.input).length > 0 && (
                      <code className="trace-input">{JSON.stringify(t.input)}</code>
                    )}
                  </div>
                </div>
              ))
            ) : (
              <p className="muted">Real tool calls will appear here as Genie works.</p>
            )}
          </div>

          <div className="panel profile">
            <div className="panel-head">
              <span className="eyebrow">YOUR PROFILE</span>
              {profile && (
                <button className="link-btn" onClick={() => setShowProfileForm((v) => !v)}>
                  {showProfileForm ? 'Cancel' : 'Edit'}
                </button>
              )}
            </div>

            {!token || showProfileForm ? (
              <div className="profile-form">
                <label>
                  Diet
                  <select value={formDiet} onChange={(e) => setFormDiet(e.target.value)}>
                    <option value="veg">Vegetarian</option>
                    <option value="vegan">Vegan</option>
                    <option value="jain">Jain</option>
                    <option value="eggetarian">Eggetarian</option>
                    <option value="nonveg">Non-vegetarian</option>
                  </select>
                </label>
                <label>
                  City
                  <input value={formCity} onChange={(e) => setFormCity(e.target.value)} />
                </label>
                <label>
                  Budget (₹)
                  <input type="number" min="50" value={formBudget} onChange={(e) => setFormBudget(e.target.value)} />
                </label>
                <label>
                  Allergens (comma-separated)
                  <input value={formAllergens} onChange={(e) => setFormAllergens(e.target.value)} placeholder="peanuts, dairy" />
                </label>
                <label>
                  Delivery address
                  <input value={formAddress} onChange={(e) => setFormAddress(e.target.value)} />
                </label>
                {!token ? (
                  <button className="preview" disabled={busy} onClick={createTestUser}>
                    Create test user
                  </button>
                ) : (
                  <button className="preview" disabled={busy} onClick={saveProfileUpdates}>
                    Save profile
                  </button>
                )}
              </div>
            ) : (
              <>
                <p>
                  <b className="cap">{profile?.diet}</b> · {profile?.city} · Budget ₹{profile?.budget}
                  <br />
                  Allergens: {profile?.allergens?.length ? profile.allergens.join(', ') : 'None listed'}
                  {profile?.address && <><br />{profile.address}</>}
                </p>
                <button className="secondary" onClick={disconnect}>Disconnect</button>
              </>
            )}
          </div>
        </aside>
      </main>

      <footer>TWIGGY GENIE · MCP-POWERED FOOD COMMERCE</footer>
    </div>
  );
}

createRoot(document.getElementById('root')).render(<App />);
