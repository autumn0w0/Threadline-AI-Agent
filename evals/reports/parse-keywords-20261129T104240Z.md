# Eval: parse (keywords)

Run 20261129T104240Z, model `gemini-3.5-flash-lite`.

| Metric | Value |
| --- | --- |
| rows | 50 |
| exact | 5 |
| exact_rate | 0.1 |
| field_accuracy | 0.192 |
| rows_with_invented_fields | 1 |
| errors | 0 |
| llm_calls | 0 |
| input_tokens | 0 |
| output_tokens | 0 |
| estimated_cost_usd | 0.0 |

**per_field**

| | correct / n |
| --- | --- |
| occasion | 0 / 38 |
| formality | 7 / 27 |
| season | 6 / 13 |
| weather | 0 / 3 |
| needs_outerwear | 7 / 8 |
| avoid_colors | 0 / 4 |
| preferred_colors | 0 / 5 |
| style_preferences | 0 / 6 |

## Failures (45)

- `What should I wear to a wedding?`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'wedding', 'formality': 'formal'}, got {}
- `Dinner with friends on Friday, smart casual`: wrong ['occasion'], invented -. expected {'occasion': 'dinner with friends', 'formality': 'smart casual'}, got {'formality': 'smart casual'}
- `job interview at a bank tomorrow`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'job interview', 'formality': 'business'}, got {}
- `job interview at a tech startup`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'job interview', 'formality': 'smart casual'}, got {}
- `beach day in July`: wrong ['occasion', 'season', 'formality'], invented -. expected {'occasion': 'beach day', 'season': 'summer', 'formality': 'casual'}, got {}
- `going to the gym`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'gym', 'formality': 'athletic'}, got {}
- `lazy Sunday at home`: wrong ['formality'], invented -. expected {'formality': 'lounge'}, got {}
- `black tie gala`: wrong ['occasion'], invented -. expected {'occasion': 'gala', 'formality': 'formal'}, got {'formality': 'formal'}
- `office meeting, it's cold and rainy`: wrong ['occasion', 'weather'], invented -. expected {'occasion': 'office meeting', 'formality': 'business', 'weather': 'cold and rainy', 'needs_outerwear': True}, got {'formality': 'business', 'needs_outerwear': True}
- `first date, nothing too formal`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'first date', 'formality': 'smart casual'}, got {'formality': 'formal'}
- `brunch, no black please`: wrong ['occasion', 'avoid_colors'], invented -. expected {'occasion': 'brunch', 'avoid_colors': ['black']}, got {}
- `I want to wear something green to the party`: wrong ['occasion', 'preferred_colors'], invented -. expected {'occasion': 'party', 'preferred_colors': ['green']}, got {}
- `minimalist look for an art gallery opening`: wrong ['occasion', 'style_preferences'], invented -. expected {'occasion': 'art gallery opening', 'style_preferences': ['minimalist']}, got {}
- `streetwear vibe for a concert`: wrong ['occasion', 'style_preferences'], invented -. expected {'occasion': 'concert', 'style_preferences': ['streetwear']}, got {}
- `classic preppy outfit for a garden party in spring`: wrong ['occasion', 'style_preferences'], invented -. expected {'occasion': 'garden party', 'season': 'spring', 'style_preferences': ['classic', 'preppy']}, got {'season': 'spring'}
- `autumn walk in the park, windy`: wrong ['weather'], invented -. expected {'season': 'autumn', 'weather': 'windy', 'needs_outerwear': True}, got {'season': 'autumn', 'needs_outerwear': True}
- `fall wedding`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'wedding', 'season': 'autumn', 'formality': 'formal'}, got {'season': 'autumn'}
- `hiking trip, might rain`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'hiking', 'formality': 'athletic', 'needs_outerwear': True}, got {'needs_outerwear': True}
- `I need a jacket for a night out`: wrong ['occasion'], invented -. expected {'occasion': 'night out', 'needs_outerwear': True}, got {'needs_outerwear': True}
- `casual coffee with a friend, avoid red and orange`: wrong ['occasion', 'avoid_colors'], invented -. expected {'occasion': 'coffee with a friend', 'formality': 'casual', 'avoid_colors': ['red', 'orange']}, got {'formality': 'casual'}
- `navy and white for a sailing trip`: wrong ['occasion', 'preferred_colors'], invented -. expected {'occasion': 'sailing trip', 'preferred_colors': ['navy', 'white']}, got {}
- `funeral`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'funeral', 'formality': 'formal'}, got {}
- `business casual for a client lunch`: wrong ['occasion'], invented -. expected {'occasion': 'client lunch', 'formality': 'smart casual'}, got {'formality': 'smart casual'}
- `conference keynote, I'm the speaker`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'conference', 'formality': 'business'}, got {}
- `long flight, want to be comfy`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'flight', 'formality': 'lounge'}, got {}
- `yoga class`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'yoga class', 'formality': 'athletic'}, got {}
- `ski trip in December`: wrong ['occasion', 'season', 'needs_outerwear'], invented -. expected {'occasion': 'ski trip', 'season': 'winter', 'needs_outerwear': True}, got {}
- `it's 35 degrees, what should I wear to the market`: wrong ['occasion', 'season'], invented -. expected {'occasion': 'market', 'season': 'summer'}, got {}
- `graduation ceremony in May`: wrong ['occasion', 'season', 'formality'], invented -. expected {'occasion': 'graduation', 'season': 'spring', 'formality': 'smart casual'}, got {}
- `bohemian outfit for a summer festival`: wrong ['occasion', 'style_preferences'], invented -. expected {'occasion': 'festival', 'season': 'summer', 'style_preferences': ['bohemian']}, got {'season': 'summer'}
- `edgy look, all black, for a gig`: wrong ['occasion', 'style_preferences', 'preferred_colors'], invented -. expected {'occasion': 'gig', 'style_preferences': ['edgy'], 'preferred_colors': ['black']}, got {}
- `romantic dinner, something in burgundy`: wrong ['occasion', 'preferred_colors'], invented -. expected {'occasion': 'romantic dinner', 'preferred_colors': ['burgundy']}, got {}
- `nothing grey or beige, I want colour`: wrong ['avoid_colors'], invented -. expected {'avoid_colors': ['grey', 'beige']}, got {}
- `Christmas party at work`: wrong ['occasion', 'season'], invented -. expected {'occasion': 'christmas party', 'season': 'winter'}, got {}
- `I want to look slimmer at the reunion`: wrong ['occasion'], invented -. expected {'occasion': 'reunion'}, got {}
- `outfit for a 40 year old woman at a christening`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'christening', 'formality': 'smart casual'}, got {}
- `¿Qué me pongo para una boda en verano?`: wrong ['occasion', 'season', 'formality'], invented -. expected {'occasion': 'boda', 'season': 'summer', 'formality': 'formal'}, got {}
- `Was soll ich zum Vorstellungsgespräch anziehen?`: wrong ['formality'], invented -. expected {'formality': 'business'}, got {}
- `Tenue décontractée pour le week-end`: wrong ['formality'], invented -. expected {'formality': 'casual'}, got {}
- `wedding guest but it's a beach wedding`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'beach wedding', 'formality': 'smart casual'}, got {}
- `light blue shirt kind of day, spring`: wrong ['preferred_colors'], invented -. expected {'season': 'spring', 'preferred_colors': ['light blue']}, got {'season': 'spring'}
- `sporty outfit for a picnic`: wrong ['occasion', 'style_preferences'], invented ['formality']. expected {'occasion': 'picnic', 'style_preferences': ['sporty']}, got {'formality': 'athletic'}
- `I hate teal and purple, dinner party tonight`: wrong ['occasion', 'avoid_colors'], invented -. expected {'occasion': 'dinner party', 'avoid_colors': ['teal', 'purple']}, got {}
- `formal-ish dinner with my in-laws`: wrong ['occasion', 'formality'], invented -. expected {'occasion': 'dinner with in-laws', 'formality': 'smart casual'}, got {'formality': 'formal'}
- `snowy day errands`: wrong ['season', 'weather'], invented -. expected {'season': 'winter', 'weather': 'snowy', 'needs_outerwear': True}, got {'needs_outerwear': True}
