"""Flask UI for the rider COD reconciliation report.

Run:  python app.py   ->  http://127.0.0.1:5000
"""
from flask import Flask, render_template_string

from reconcile import DataError, reconcile_with_warnings

app = Flask(__name__)

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Rider COD Reconciliation</title>
<style>
 body{font-family:system-ui,sans-serif;margin:24px;color:#222}
 table{border-collapse:collapse;margin:8px 0 20px}
 th,td{border:1px solid #bbb;padding:5px 10px;text-align:left}
 th{background:#f0f0f0} td.n{text-align:right}
 .neg{color:#b00020;font-weight:600} .pos{color:#0a6b2d;font-weight:600}
 .warn{background:#fff4d6;border:1px solid #e0b100;padding:6px 14px;max-width:900px}
 .note{color:#555;font-size:.9em;max-width:900px}
</style></head><body>
<h1>Rider COD Reconciliation</h1>
<p class="note">Collected counts only valid collections by the assigned rider (no duplicates,
negatives, wrong-rider or unknown-shipment rows). Difference = collected &minus; expected;
negative means the rider is short.</p>

{% if warnings %}<div class="warn"><b>Data warnings</b><ul>
{% for w in warnings %}<li>{{ w }}</li>{% endfor %}</ul></div>{% endif %}
<h2>Summary</h2>
<table>
<tr><th>Rider</th><th>Expected</th><th>Collected</th><th>Difference</th>
<th>Cash</th><th>UPI</th><th>Positive amounts logged but not counted</th><th>Issues</th><th>Status</th></tr>
{% for r in reports %}
<tr><td><a href="#{{ r.rider_id }}">{{ r.rider_id }}</a></td>
<td class="n">{{ "%g"|format(r.total_expected) }}</td>
<td class="n">{{ "%g"|format(r.total_collected) }}</td>
<td class="n {{ 'neg' if r.difference < 0 else ('pos' if r.difference > 0 else '') }}">{{ "%+g"|format(r.difference) }}</td>
<td class="n">{{ "%g"|format(r.cash_collected) }}</td>
<td class="n">{{ "%g"|format(r.upi_collected) }}</td>
<td class="n">{{ "%g"|format(r.uncounted_amount) }}</td>
<td class="n">{{ r.mismatches|length }}</td>
<td>{{ r.status }}</td></tr>
{% endfor %}
<tr><th>Total</th><th class="n">{{ "%g"|format(reports|sum(attribute='total_expected')) }}</th>
<th class="n">{{ "%g"|format(reports|sum(attribute='total_collected')) }}</th>
<th class="n">{{ "%+g"|format(reports|sum(attribute='difference')) }}</th>
<th></th><th></th><th></th><th></th><th></th></tr>
</table>

{% for r in reports %}
<h2 id="{{ r.rider_id }}">{{ r.rider_id }} &mdash; mismatched shipments</h2>
{% if r.mismatches %}
<table>
<tr><th>Shipment</th><th>Reason</th><th>Expected</th><th>Collected</th><th>Details</th></tr>
{% for m in r.mismatches %}
<tr><td>{{ m.shipment_id }}</td><td>{{ m.reason }}</td>
<td class="n">{{ "-" if m.expected_amount is none else "%g"|format(m.expected_amount) }}</td>
<td class="n">{{ "-" if m.collected_amount is none else "%g"|format(m.collected_amount) }}</td>
<td>{{ m.details }}</td></tr>
{% endfor %}
</table>
{% else %}<p>All shipments match.</p>{% endif %}
{% endfor %}
</body></html>"""


@app.route("/")
def index():
    try:
        reports, warnings = reconcile_with_warnings()
    except DataError as e:
        return render_template_string(
            "<h1>Cannot build report</h1><p>{{ m }}</p>", m=str(e)), 500
    return render_template_string(PAGE, reports=reports, warnings=warnings)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
