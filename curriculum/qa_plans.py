"""
Lesson plans to the school's quality-assurance standard (the school's own three prompts):

A. write_plan   — a teacher's lesson plan from a week of the scheme of work, in the school's template, EXACTLY.
B. improve_plan — quality assurance reviews a plan and rewrites it to a high QA standard.
C. score_plan   — quality assurance scores a plan on the five-criterion rubric (1–3 each, out of 15);
                  12–15 is APPROVED, below 12 is REVISE with the exact corrections.
The totals and the verdict are always worked out here, never taken from the AI.
"""
from assistant.providers import AIError, complete

TEMPLATE = """1. LESSON INFORMATION
Class / Grade:
Subject:
Topic:
Date:
Teacher's Name:
Duration:
Week / Term:
Class Size:

2. WHAT WILL LEARNERS BE ABLE TO DO?
(By the end of this lesson, learners should be able to:)

3. MATERIALS, KEY WORDS & VIDEO
Materials / Resources Needed:
Key Words Learners Will Meet:
Video Title / Topic:
Source / Link:
Used During Which Step:
Length of Clip:

4. REACHING EVERY LEARNER
Needs Support:
On Track:
Ready for More:

5. LESSON STEPS
Starter (with time):
Teach (with time):
Practice (with time):
Wrap-up (with time):

6. HOW WILL YOU KNOW THEY'VE LEARNED IT?
Assessment:
Homework:

7. SIGN-OFF
Class Teacher:
HOD:
Quality Assurance:"""

REQUIREMENTS = """- Objectives must be 2–3 clear, measurable statements using action verbs (define, explain, identify, describe).
- Lesson steps must include BOTH teacher actions and learner actions.
- Practice must be an active task (not just "discussion").
- Include at least one video and explain exactly how it is used.
- Differentiation must include:
  • Needs Support (scaffolding)
  • On Track (core task)
  • Ready for More (extension task)
- Assessment MUST directly check each objective.
- Use clear, professional teacher language.
- Be specific. Avoid vague phrases.
- The plan should fit perfectly into the template.
- The lesson should be planned around {minutes} minutes."""

CRITERIA = [('objectives', 'Objectives'), ('steps', 'Lesson Steps'), ('assessment', 'Assessment Alignment'),
            ('differentiation', 'Differentiation'), ('materials', 'Materials & Video Use')]
PASS_MARK = 12


def _clip(value, n):
    return str(value or '').strip()[:n]


def write_plan(tenant, user, info, minutes=35):
    """info: class, subject, topic, date, teacher, week, term, class_size, scheme (the week's scheme text)."""
    if not info.get('topic'):
        raise AIError('Choose the week and topic from the scheme of work (or type the topic) first.')
    minutes = max(20, min(int(minutes or 35), 120))
    prompt = f"""You are an expert teacher and instructional planner.

Use the lesson plan template below EXACTLY as structured. Do not skip any section. Do not simplify.

Use the scheme of work provided to extract:
- Week
- Topic
- Learning objectives

Then generate a HIGH-QUALITY, QA-STANDARD lesson plan.

REQUIREMENTS:
{REQUIREMENTS.format(minutes=minutes)}

---

SCHEME OF WORK:
{info.get('scheme') or f"Week {info.get('week')}: {info.get('topic')}"}

LESSON INFORMATION TO USE AS GIVEN:
Class / Grade: {info.get('class')}
Subject: {info.get('subject')}
Topic: {info.get('topic')}
Date: {info.get('date')}
Teacher's Name: {info.get('teacher')}
Duration: {minutes} minutes
Week / Term: Week {info.get('week')} / {info.get('term')}
Class Size: {info.get('class_size')}

---

TEMPLATE (USE EXACT STRUCTURE):

{TEMPLATE}

---

Leave the three SIGN-OFF lines empty. Pitch the content at {info.get('class')} level with Nigerian examples.
Return a JSON object with:
  "title": a short lesson title,
  "objectives": the 2-3 objectives, one per line,
  "plan": the full lesson plan as plain text, following the template headings exactly."""
    data = complete(tenant, 'lesson_plan', 'You write precise, professional lesson plans for a Nigerian school.',
                    prompt, user=user, json_mode=True, max_tokens=2600, temperature=0.5).data or {}
    if not isinstance(data, dict) or not data.get('plan'):
        raise AIError('The AI reply was incomplete — please try again.')
    return {'title': _clip(data.get('title') or info.get('topic'), 200),
            'objectives': _clip(data.get('objectives'), 2000), 'content': _clip(data.get('plan'), 20000)}


def improve_plan(tenant, user, plan_text, minutes=35):
    if not (plan_text or '').strip():
        raise AIError('This lesson plan is empty.')
    prompt = f"""You are a Quality Assurance Officer in a school.

Review the lesson plan below using high instructional standards.

Do the following:
1. Identify all weaknesses in:
- Objectives (clarity, measurability)
- Lesson steps (teacher vs learner actions)
- Practice activity (must be active and specific)
- Assessment (must align with objectives)
- Differentiation (must include 3 clear levels)

2. Rewrite the lesson plan to meet a HIGH QA STANDARD.

3. Ensure:
- Objectives are 2–3 and measurable
- Teaching is clear and structured
- Practice is engaging and task-based
- Assessment directly checks each objective
- Language is professional and specific

Keep the school's template headings exactly:
{TEMPLATE}

Keep the lesson information (class, subject, topic, date, teacher, duration, week, class size) as given. The lesson is
about {minutes} minutes.

Return ONLY the improved lesson plan, as plain text.

LESSON PLAN:
{plan_text[:12000]}"""
    result = complete(tenant, 'plan_review', 'You are a strict, professional school quality assurance officer.',
                      prompt, user=user, max_tokens=2600, temperature=0.4)
    text = (result.text or '').strip()
    if len(text) < 200:
        raise AIError('The AI reply was incomplete — please try again.')
    return text[:20000]


def score_plan(tenant, user, plan_text):
    """{'scores': {criterion: 1-3}, 'total', 'verdict', 'corrections'} — the AI's suggestion, for QA to confirm."""
    if not (plan_text or '').strip():
        raise AIError('This lesson plan is empty.')
    names = '\n'.join(f'- {label}' for _k, label in CRITERIA)
    prompt = f"""You are a Quality Assurance evaluator.

Score this lesson plan using this rubric (1–3 scale):

Criteria:
{names}

Tasks:
1. Give a score (1–3) for each criterion
2. Give total score out of 15
3. State if:
- APPROVED (12–15)
- REVISE (below 12)
4. If REVISE, list exact corrections needed.

Be strict and professional.

Return a JSON object: {{"objectives": 1-3, "steps": 1-3, "assessment": 1-3, "differentiation": 1-3,
"materials": 1-3, "corrections": "the exact corrections needed, one per line (empty if approved)"}}

LESSON PLAN:
{plan_text[:12000]}"""
    data = complete(tenant, 'plan_review', 'You are a strict, professional school quality assurance evaluator.',
                    prompt, user=user, json_mode=True, max_tokens=900, temperature=0.2).data or {}
    if not isinstance(data, dict):
        raise AIError('The AI reply was incomplete — please try again.')
    scores = {}
    for key, _label in CRITERIA:
        try:
            scores[key] = max(1, min(3, int(data.get(key))))
        except (TypeError, ValueError):
            raise AIError('The AI did not score every criterion — please try again.')
    return {**summarise(scores), 'corrections': _clip(data.get('corrections'), 3000)}


def summarise(scores):
    total = sum(scores.values())
    return {'scores': scores, 'total': total, 'verdict': 'APPROVED' if total >= PASS_MARK else 'REVISE'}
