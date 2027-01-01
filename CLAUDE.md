# Rules for working in this repository

## Never send patient data to an AI

No name, phone number, email, visit, date, note, reply or any other detail of a clinic's patient may be put in an AI prompt.
This holds for texts, emails, WhatsApp messages, call scripts and anything we add later.

- The AI may only draft **reusable templates** for a general group, from the fixed choices in `TemplateSpec`
  (`apps/api/app/modules/ai_agent/template_prompt.py`). Do not add a free-text field to it.
- A platform admin approves each template in `/admin`. Our own code then picks one and fills in `{first_name}` and the other details.
- Uploading a file must never start an AI call that holds a patient's details.
- Every AI call goes through `ai_agent._generate` and says whether its input can hold patient data. `AI_PATIENT_DATA_ALLOWED` stays
  off in every environment. Do not turn it on.
- `apps/api/tests/test_no_patient_data_to_ai.py` guards this. Extend it with every new AI feature. Never weaken it.
