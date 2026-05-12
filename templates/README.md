# Proposal Template Authoring Guide

Use these exact tags inside your physical Microsoft Word `.docx` template when rendering with `docxtpl`.

## 1. Simple variable replacement

Type variables exactly like this:

```text
Client Name: {{ client_name }}
Project Name: {{ project_name }}
Proposal Date: {{ proposal_date }}
Prepared By: {{ prepared_by }}
Total Cost: {{ total_cost }}
Timeline: {{ timeline_weeks }}
Executive Summary: {{ executive_summary }}
Frontend Stack: {{ tech_stack.frontend }}
Backend Stack: {{ tech_stack.backend }}
Database: {{ tech_stack.database }}
Infrastructure: {{ tech_stack.infrastructure }}
```

## 2. Dynamic table rows using loops

Create a normal Word table first.

### Example: sprint table

Header row:

```text
Sprint | Duration | Focus
```

Use three rows under the header:

Loop start row, first cell:

```text
{%tr for sprint in sprints %}
```

Template data row:

```text
Cell 1: {{ sprint.name }}
Cell 2: {{ sprint.duration }}
Cell 3: {{ sprint.focus }}
```

Loop end row, first cell:

```text
{%tr endfor %}
```

`docxtpl` will repeat the template data row once per sprint.

### Example: team resource table

Header row:

```text
Role | Allocation | Skills
```

Use three rows under the header:

Loop start row, first cell:

```text
{%tr for member in team_resources %}
```

Template data row:

```text
Cell 1: {{ member.role }}
Cell 2: {{ member.allocation }}
Cell 3: {{ member.skills }}
```

Loop end row, first cell:

```text
{%tr endfor %}
```

### Example: standard paragraph loop

For non-table repeated text, use normal Jinja tags:

```text
{% for item in assumptions %}
- {{ item }}
{% endfor %}
```

### Example: table row loop summary

If you only want the short reminder:

```text
Header row
Row 2, first cell: {%tr for sprint in sprints %}
Row 3: {{ sprint.name }} | {{ sprint.duration }} | {{ sprint.focus }}
Row 4, first cell: {%tr endfor %}
```

### Old incorrect pattern to avoid

Do not put the row loop start and end tags inline with content like this:

```text
{%tr for sprint in sprints %}{{ sprint.name }}
{{ sprint.duration }}
{{ sprint.focus }}{%tr endfor %}
```

## 3. Conditional sections

If you want a section to appear only when there is data:

```text
{% if assumptions %}
Assumptions and Exclusions
{% for item in assumptions %}
- {{ item }}
{% endfor %}
{% endif %}
```

## 4. Important Word authoring rules

- Keep each Jinja tag as plain text in the document.
- Do not split a single tag across multiple Word text runs if possible.
- For table row loops, put `{%tr for ... %}` and `{%tr endfor %}` on their own rows around the repeated row.
- Use the exact variable names expected by the Python payload.

## 5. Matching payload keys

The renderer expects keys like:

- `client_name`
- `project_name`
- `proposal_date`
- `prepared_by`
- `total_cost`
- `timeline_weeks`
- `executive_summary`
- `tech_stack`
- `sprints`
- `team_resources`
- `assumptions`

## 6. Starter template generator

If you want a ready-made `.docx` template with the correct tags already inserted, run:

```bash
python templates/create_starter_template.py
```

This will create:

```text
templates/starter_proposal_template.docx
```

You can then use that file directly with:

```python
from src.generation import generate_proposal, sample_payload

generate_proposal(
    json_data=sample_payload(),
    template_path="templates/starter_proposal_template.docx",
    output_path="output/generated_proposal.docx",
)
```

## 7. Sales-style template generator

To create a more realistic sales proposal template based on your actual Ahex proposal structure, run:

```bash
python templates/create_sales_style_template.py
```

This will create:

```text
templates/sales_style_proposal_template.docx
```

Use it with the sample payload here:

```text
samples/sales_style_proposal_payload.json
```

## 8. Dynamic style profile (recommended)

If you want the sales-style template to mirror the section order and headings from your
real sales proposals, generate a profile first:

```bash
python templates/build_sales_style_profile.py
```

This creates:

```text
templates/sales_style_profile.json
```

Then rebuild the template:

```bash
python templates/create_sales_style_template.py
```

The template generator will automatically apply the profile when it exists, and it will
skip optional sections when there is no data (for example, no support scope or assumptions).

To generate both the sales-style template and a rendered sample proposal in one step, run:

```bash
python templates/render_sales_style_sample.py
```

This will create:

```text
output/sales_style_sample_proposal.docx
```
