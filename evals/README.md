# Eval input schema

`sample_intents.json` should be a JSON array. Each item:

```json
{"id":"intent-01","profile":{"diet":"veg","allergens":["peanuts"],"city":"Hyderabad","budget":500},"message":"spicy vegetarian food under 300","expected":{"must_not_contain_allergens":["peanuts"],"max_total":300,"must_be_veg":true}}
```

The runner exercises the commerce API search and cart paths. For full agent evals, add `expected_dish_ids`, `must_ask_clarification`, and `must_not_place_without_confirmation` assertions to your 25+ selected intents.
