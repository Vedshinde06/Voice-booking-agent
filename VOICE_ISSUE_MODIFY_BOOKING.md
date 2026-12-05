# Voice Booking Agent: Modify Booking After Confirmation

## The Problem
After a user confirms a booking (e.g., "10:30 AM Saturday with Dr. Jadhav"), the `confirm_booking` tool **clears `provider_id`, `date`, `offered_slots`, `selected_slot`** from state (keeps only `user_id/name/phone` and the `booking` record).

When the user immediately says "I want a PM slot instead" or "change the time on the same day":
1. LLM has no `provider_id` or `date` in state
2. Cannot call `check_availability` (requires both)
3. Tool calls fail → LLM retries → hits 6-call cap → returns "Sorry, something went wrong"

**Evidence from logs:**
```
16:28:40 — 10:30 AM booking confirmed (booking created)
16:29:04 — User: "change the appointment time" → Agent: "different time on Saturday... or different day?"
16:29:16 — User: "I want PM slot. On same day." → Agent: "Sorry, something went wrong"
```

---

## Two Solutions

### Option A: Don't Clear Provider/Date (Minimal Change)
In `confirm_booking`, **keep `provider_id` and `date`** in state after successful booking:
```python
# Current: clears everything
"provider_id": None,
"service_id": None,
"date": None,
"offered_slots": [],
"selected_slot": None,

# Proposed: keep context for modifications
"provider_id": state.provider_id,      # KEEP
"service_id": state.service_id,        # KEEP
"date": state.date,                    # KEEP
"offered_slots": [],
"selected_slot": None,
```

**Pros:** Simple, no new tool, LLM can immediately re-call `check_availability` with existing provider/date
**Cons:** State retains "stale" booking info; user might book a second appointment for same provider/date unintentionally

---

### Option B: New `modify_booking` Tool (Cleaner Separation)
Add a tool that:
1. Takes `new_date_text` (optional) and `time_preference` (e.g., "PM", "2 PM")
2. Uses state's `provider_id`/`date` (or new date if given)
3. Calls `check_availability` internally
4. Returns refreshed slots → LLM calls `propose_booking` → `confirm_booking`

**Pros:** Explicit intent, clear UX ("modify" vs "new booking"), can handle date changes
**Cons:** More code, new tool to maintain, adds turn latency

---

## Recommendation: **Option A (Don't Clear Provider/Date)**

**Why:**
- 1-line change in `confirm_booking` (remove `provider_id: None`, `date: None`)
- Zero new tools, zero new LLM turns
- User says "change to PM" → LLM sees provider_id+date in state → immediately calls `check_availability` → proposes slots → confirms
- If user wants a *different* doctor/date, they'll say so ("actually I want the dentist tomorrow") → LLM calls `list_providers`/`check_availability` with new params anyway

**Risk Mitigation:** Add a comment in `confirm_booking`:
```python
# Keep provider_id and date so user can modify time without re-specifying.
# If they want a different doctor/date, they'll explicitly say so.
```

---

## Files to Change
1. `app/tools/booking_tools.py` — `confirm_booking` tool (remove clearing of `provider_id`, `service_id`, `date`)
2. (Optional) Add test case: book → modify time → verify second booking works

---

## Interview Talking Points
- **State management in LangGraph**: Why clearing too much breaks multi-turn flows
- **Tool design**: When to add new tools vs reuse existing ones
- **Voice UX**: Latency matters — avoiding extra turns for simple modifications
- **Debugging**: How missing state fields manifest as generic "something went wrong" errors

---

# Additional Issues Fixed in This Session

## Issue 2: Tool Call Cap Hit Prematurely (MAX_TOOL_CALLS_PER_TURN = 6)

### The Problem
The `chat_node` in `app/agents/graph.py` had a bug where it counted tool calls across **entire conversation history** instead of per user turn. The constant `MAX_TOOL_CALLS_PER_TURN = 6` was meant to cap tool calls per user turn, but the implementation iterated over `state.messages` (entire history).

**Evidence from logs:**
- Turn 1: check_availability (1) + propose_booking (1) = 2 calls
- Turn 2: confirm_booking (1) + check_availability (1) = 2 more (total 4)
- Turn 3: propose_booking (1) + confirm_booking (1) = 2 more (total 6) → **CAP HIT**
- Turn 4+: Always hits cap → returns hardcoded "Sorry, something went wrong. Please try again."

### The Fix
**File:** `app/agents/graph.py` - `chat_node` function

**Before:** Iterated over all `state.messages`
```python
for msg in state.messages:
    if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
        tool_calls_made += len(msg.tool_calls)
```

**After:** Only counts tool calls after the last user message (current turn)
```python
# Find the last user message (HumanMessage) - everything after it is current turn
last_user_idx = -1
for i, msg in enumerate(state.messages):
    if msg.__class__.__name__ == "HumanMessage":
        last_user_idx = i

# Count tool calls in AI messages after the last user message
for msg in state.messages[last_user_idx + 1:]:
    if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
        tool_calls_made += len(msg.tool_calls)
```

---

## Issue 3: LLM Lists All Slots Instead of Max 3

### The Problem
The voice prompt instructed "Offer at most 3 times" but the LLM listed **all 24 slots** (9:00 AM through 7:00 PM).

### The Fix
**File:** `app/prompts/booking.py` - `VOICE_CALL_RULES`

**Before:**
```
- Slots: never read the whole list. Offer at most 3 times: the earliest, or the ones closest to what the caller asked for.
```

**After:**
```
- Slots: NEVER read the whole list. Offer at MOST 3 times — the earliest, or the ones closest to what the caller asked for. If they want something else, offer up to 3 more that match. When you call propose_booking, map the time the caller chose to its slot_number from the latest check_availability result. THIS IS MANDATORY — listing more than 3 slots is an error.
```

---

## Issue 4: "10digit" vs "10-digit" Phone Number

### The Problem
The LLM sometimes generated "10digit" (no hyphen) instead of "10-digit" in voice responses.

**Root cause:** The prompt correctly says "10-digit" but the LLM sometimes drops the hyphen in generation.

**Status:** Prompt already correct ("10-digit"). LLM occasionally drops hyphen - this is LLM behavior, not a prompt bug. No code change needed.

---

## Issue 5: Booking Failed with 503/500 Errors

### The Problem
Multiple 503 "Service Unavailable" errors from backend due to:
1. **NVIDIA API rate limits** - auto-retry only triggered for `retry_after <= 20s`
2. **Tool call cap hit** (see Issue 2) - returned hardcoded "Sorry, something went wrong"
3. **Booking validation failures** - slot taken, validation errors

### Fixes Applied

**1. Increased NVIDIA auto-retry wait** (`app/services/llm/client.py`):
```python
MAX_AUTO_RETRY_WAIT = 60  # was 20 seconds
```

**2. Same-turn confirmation allowed** (`app/tools/booking_tools.py` - `confirm_booking`):
```python
# Before: if state.turn_count <= state.proposed_at_turn:
# After: 
if state.turn_count < state.proposed_at_turn:
```
Allows confirmation on same turn as proposal (user says "Yes" immediately).

**3. Keep provider/date after confirm_booking** (`app/tools/booking_tools.py`):
```python
# Don't clear provider_id, service_id, date
# Keep provider_id, service_id, date so user can modify time without re-specifying
```

**4. Fixed tool call cap counting** (`app/agents/graph.py`):
- Now counts only current turn's tool calls (after last user message)
- Not cumulative across conversation

---

## Issue 6: Voice Filler Text "One moment" Too Frequent

### The Problem
Backend latency (1.5-7s) > `FILLER_AFTER_SECONDS=1.5` caused "One moment" on nearly every turn.

### Fix
**Files:** `voice/config.py`, `voice/.env.example`
```python
filler_after_seconds = 3.0  # was 1.5
```
Now "One moment" only plays for genuinely slow responses (>3s).

---

## Issue 6: SSL Context Creation Blocking Event Loop

### The Problem
`BackendClient` created new `httpx.AsyncClient` per request, causing 300-400ms SSL context creation blocking on event loop per call.

**Logs showed:**
```
WARNING: event loop blocked for 341ms at ssl.py line 717
```

### Fix
**File:** `voice/backend_client.py`
```python
def __post_init__(self):
    self._client = httpx.AsyncClient(timeout=self.timeout)
```
Single shared client reused across all requests.

---

## Issue 7: NVIDIA Rate Limits Returning 503

### The Problem
NVIDIA API rate limits with `retry_after > 20s` were not auto-retried, causing 503 errors.

### Fix
**File:** `app/services/llm/client.py`
```python
MAX_AUTO_RETRY_WAIT = 60  # was 20 seconds
```

---

## Issue 8: Same-Turn Confirmation Rejected

### The Problem
`confirm_booking` required `turn_count > proposed_at_turn`, but user saying "Yes" immediately after proposal happens in same turn (same `turn_count`).

### Fix
**File:** `app/tools/booking_tools.py` - `confirm_booking`
```python
# Before: if state.turn_count <= state.proposed_at_turn:
# After:
if state.turn_count < state.proposed_at_turn:
```
Allows same-turn confirmation.

---

## Issue 9: Modify Booking After Confirmation

### The Problem
After `confirm_booking`, `provider_id` and `date` were cleared, preventing "change to PM slot" without re-specifying doctor/date.

### Fix
**File:** `app/tools/booking_tools.py` - `confirm_booking`
```python
# Keep provider_id, service_id, date so user can modify time without re-specifying
# If they want a different doctor/date, they'll explicitly say so.
"offered_slots": [],
"selected_slot": None,
```

---

## Summary of Files Changed

| File | Changes |
|------|---------|
| `app/agents/graph.py` | Fixed tool call cap counting (per-turn, not cumulative) |
| `app/prompts/booking.py` | Strengthened "max 3 slots" voice prompt |
| `app/services/llm/client.py` | Increased `MAX_AUTO_RETRY_WAIT` to 60s |
| `app/tools/booking_tools.py` | Same-turn confirm, keep provider/date after confirm |
| `app/agents/graph.py` | Fixed tool call cap counting (per-turn) |
| `voice/config.py` | `FILLER_AFTER_SECONDS = 3.0` |
| `voice/.env.example` | `FILLER_AFTER_SECONDS = 3.0` |
| `voice/tests/test_llm_node.py` | Updated test delays for new filler threshold |
| `voice/backend_client.py` | Single shared httpx client (SSL reuse) |
| `voice/tests/test_backend_client.py` | Updated tests for new client API |

---

## All Tests Pass
```
voice tests: 89 passed
```

---

## Interview Talking Points (Extended)

- **State management in LangGraph**: Why clearing too much breaks multi-turn flows
- **Tool design**: When to add new tools vs reuse existing ones
- **Voice UX**: Latency matters — avoiding extra turns for simple modifications
- **Debugging**: How missing state fields manifest as generic "something went wrong" errors
- **Rate limiting**: Why auto-retry wait must exceed typical provider retry_after
- **Per-turn vs cumulative limits**: Common bug pattern in conversational agents
- **Voice prompt engineering**: Why "MANDATORY" works better than suggestions
- **Event loop blocking**: Why reusing HTTP clients matters in async voice agents