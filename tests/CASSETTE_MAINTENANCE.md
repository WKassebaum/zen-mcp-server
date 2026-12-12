# HTTP Cassette Testing - Maintenance Guide

## Overview

This project uses HTTP cassettes (recorded HTTP interactions) to test API integrations without making real API calls during CI. This document explains how the cassette system works and how to maintain it.

## How Cassette Matching Works

### Standard Matching (All Other Models)

For every model not covered by semantic matching (below), cassettes match requests using:
- HTTP method (GET, POST, etc.)
- Request path (/v1/chat/completions, etc.)
- **Exact hash of the request body**

If ANY part of the request changes, the hash changes and the cassette won't match.

### Semantic Matching (o3* and gpt-6* Models)

**Scope**: requests whose `model` starts with `o3` or `gpt-6` (see `_is_o3_model_request()`). The only semantic-matching cassette in the repo today is `responses_gpt6_luna_basic_math.json` (gpt-6-luna over the Responses API).

**Problem**: these requests carry system prompts and conversation memory instructions that change frequently with code updates. Using exact hash matching would require re-recording cassettes after every prompt change.

**Solution**: semantic-matching models compare only:
- `model` (e.g., "gpt-6-luna", "o3-mini")
- `reasoning` (the whole object, e.g. `{"effort": "medium"}`)
- `user_question`: the text of the **last** `input` message when it is a user message, cut down to the part between `=== USER REQUEST ===` and `=== END REQUEST ===` when those markers are present

**Ignored fields** (can change without breaking cassettes):
- The system prompt (on the Responses API path it is sent as an earlier user message, so it is not the last message)
- Every earlier `input` message, including replayed conversation turns
- Conversation memory instructions and follow-up guidance outside the USER REQUEST markers
- `temperature`, `store`, token limits and any other top-level parameter

### Example

These two requests will match with semantic matching:

```json
// Request 1 - Old system prompt
{
  "model": "gpt-6-luna",
  "reasoning": {"effort": "medium"},
  "input": [{
    "role": "user",
    "content": [{
      "text": "Old system prompt v1...\n\n=== USER REQUEST ===\nWhat is 2 + 2?\n=== END REQUEST ===\n\nOld instructions..."
    }]
  }]
}

// Request 2 - New system prompt (DIFFERENT)
{
  "model": "gpt-6-luna",
  "reasoning": {"effort": "medium"},
  "input": [{
    "role": "user",
    "content": [{
      "text": "New system prompt v2...\n\n=== USER REQUEST ===\nWhat is 2 + 2?\n=== END REQUEST ===\n\nNew instructions..."
    }]
  }]
}
```

Both extract the same semantic content:
```json
{
  "model": "gpt-6-luna",
  "reasoning": {"effort": "medium"},
  "user_question": "What is 2 + 2?"
}
```

## When to Re-Record Cassettes

### You MUST re-record when:

1. **The user's test question changes**
   - Example: Changing "What is 2 + 2?" to "What is 3 + 3?"

2. **Core parameters change**
   - Model name changes (gpt-6-luna → gpt-6-sol)
   - Reasoning effort changes (medium → high)
   - For standard-matching models only: temperature or any other parameter changes

3. **For standard-matching models: ANY request body change**

### You DON'T need to re-record when (semantic-matching models only: o3*, gpt-6*):

1. **System prompts change**
   - Semantic matching ignores these

2. **Conversation memory instructions change**
   - Follow-up guidance text changes
   - Token limit instructions change

3. **Sampling or storage parameters change**
   - `temperature`, `store`, token limits (not part of the semantic signature)

4. **Response format instructions change**
   - As long as the user's actual question stays the same

## How to Re-Record a Cassette

### Step 1: Delete the Old Cassette

```bash
rm tests/openai_cassettes/<cassette_name>.json
```

### Step 2: Run the Test with Real API Key

Every test not marked `integration` runs with dummy API keys and no network (`tests/conftest.py`, `tests/network_guard.py`). So a plain `pytest` run never records: a unit test with a missing cassette skips instead. Integration tests (`@pytest.mark.integration`) record with the keys from the environment:

```bash
python -m pytest tests/test_consensus_integration.py -m integration -v
```

To record a cassette for a unit test, mark it `integration` for that one run with a throwaway plugin. Keep the plugin outside the repo:

```python
# /tmp/record_plugin.py
import pytest

TARGETS = {"test_chat_auto_mode_with_openai"}  # the test names to record


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.name in TARGETS:
            item.add_marker(pytest.mark.integration)
```

```bash
PYTHONPATH=/tmp python -m pytest tests/test_chat_openai_integration.py -p record_plugin -m integration -v
```

The test will:
1. Detect the missing cassette
2. Make a real API call
3. Record the interaction (`tests/pii_sanitizer.py` blanks keys, organization and project IDs, and cookies)
4. Save it as a new cassette

### Step 3: Verify the Cassette Works in Replay Mode

```bash
# Test with dummy key (forces replay mode)
OPENAI_API_KEY="dummy-key" python -m pytest tests/test_responses_api_output_text.py -v
```

### Step 4: Commit the New Cassette

```bash
git add tests/openai_cassettes/<cassette_name>.json
git commit -m "chore: re-record cassette for <test_name>"
```

## Troubleshooting

### Error: "No matching interaction found"

**Cause**: The request body has changed in a way that affects the hash.

**For semantic-matching models (o3*, gpt-6*)**: This should NOT happen due to semantic matching. If it does:
1. Check if the user question changed
2. Check if model name or reasoning effort changed
3. Verify semantic matching is working (run `test_cassette_semantic_matching.py`)

**For standard-matching models**: This is expected when request changes. Re-record the cassette.

**Solution**: Re-record the cassette following the steps above.

### Error: "Cassette file not found"

**Cause**: Cassette hasn't been recorded yet or was deleted.

**Solution**: Re-record the cassette with a real API key.

### CI Fails but Local Tests Pass

**Cause**:
1. You recorded with uncommitted code changes
2. CI is running different code than your local environment

**Solution**:
1. Commit all your changes first
2. Then re-record cassettes
3. Commit the cassettes

## Best Practices

### 1. Keep Test Questions Simple
- Use simple, stable questions like "What is 2 + 2?"
- Avoid questions that might elicit different responses over time

### 2. Document Cassette Recording Conditions
- Add comments in tests explaining when recorded
- Note any special setup required

### 3. Use Semantic Matching for Prompt-Heavy Tests
- If your test involves lots of system prompts, use a semantic-matching model (o3*, gpt-6*)
- Or extend semantic matching to other models if needed

### 4. Test Both Record and Replay Modes
- Always verify cassettes work in replay mode
- Ensure tests can record new cassettes when needed

### 5. Don't Commit Cassettes with Secrets
- The recording system sanitizes API keys automatically
- But double-check for any other sensitive data

## Implementation Details

### Semantic Matching Code

The semantic matching is implemented in `tests/http_transport_recorder.py`:

- `_is_o3_model_request()`: Detects o3* and gpt-6* model requests (the name predates gpt-6)
- `_extract_semantic_fields()`: Extracts only essential fields
- `_get_request_signature()`: Generates hash from semantic fields

### Adding Semantic Matching to Other Models

To add semantic matching for other models:

1. Update `_is_o3_model_request()` to include your model
2. Update `_extract_semantic_fields()` if needed
3. Add tests in `test_cassette_semantic_matching.py`

Example:
```python
def _is_o3_model_request(self, content_dict: dict) -> bool:
    """Check if this request should use semantic matching."""
    model = content_dict.get("model", "")
    return model.startswith(("o3", "gpt-6", "your-model-prefix"))  # add prefixes here
```

## Questions?

If you encounter issues with cassette testing:

1. Check this guide first
2. Review existing cassette tests for examples
3. Run semantic matching tests to verify the system
4. Open an issue if you find a bug in the matching logic

## Dual-Model Cassette Coverage

Some integration tests maintain cassettes for multiple model variants to ensure regression coverage across model families. For example:

### Consensus Tool Cassettes

The `test_consensus_integration.py` test is parameterized over OpenAI models through the `CONSENSUS_CASSETTES` dictionary. Today it covers only `gpt-5.2` (`tests/openai_cassettes/consensus_step1_gpt52_for.json`); the `gpt-5` case and its cassette were removed when OpenAI retired `gpt-5` in December 2026. To cover another model, add a cassette path to the dictionary and a value to `@pytest.mark.parametrize`.

**To re-record the cassette:**

```bash
rm tests/openai_cassettes/consensus_step1_gpt52_for.json
python -m pytest "tests/test_consensus_integration.py::test_consensus_multi_model_consultations[gpt-5.2]" -m integration -v
```

## Related Files

- `tests/http_transport_recorder.py` - Cassette recording/replay implementation
- `tests/transport_helpers.py` - Helper functions for injecting transports
- `tests/test_cassette_semantic_matching.py` - Tests for semantic matching
- `tests/test_responses_api_output_text.py` - Example of cassette usage
- `tests/test_consensus_integration.py` - Example of dual-model cassette coverage
- `tests/openai_cassettes/` - Directory containing recorded cassettes
