# How the demonstration documents were created

All documents in `demos/*/source/` are **synthetic**. They describe two fictional companies,
*Tidewater Marine Services* (HR demo) and *Harbourline Ship Management* (procurement demo).
Every supplier, maker and part number is invented, and no real policy, price list or catalogue was copied.
The documents were written by the AI coding assistant (Claude, via Claude Code) during development,
using the prompts below. `demos/build_documents.py` then converts the committed source text into the file
formats the factory ingests (DOCX, PDF, TXT, CSV). `python demos/build_documents.py` regenerates
`demos/*/documents/` from `source/` with identical text content. DOCX and PDF files embed creation
timestamps, so their bytes (and SHA-256) differ between builds. The committed `documents/` are the exact
files the recorded demo runs ingested.

The prompts are recorded here because the project rules require that synthetic data be traceable to the
instructions that produced it.

---

## Demo 1: HR policy assistant (Tidewater Marine Services)

The first two documents were created in Milestone 08 to test evaluation, and are reused unchanged.

> **Prompt (hr_handbook, travel_policy):** Write a short but realistic HR handbook for the shore staff of a
> fictional ship-management company called Tidewater Marine Services. Use eight numbered sections:
> Annual Leave, Requesting Leave, Carry Over, Sick Leave, Parental Leave, Attendance, Benefits and
> Escalation Procedure. Each section is one paragraph with two to four concrete, checkable rules (numbers
> of days, deadlines, thresholds, who approves). Then write a separate one-page Travel and Expenses Policy
> with sections Business Travel, Travel Days and Leave, and Expenses, again with concrete numbers.
> State in the title that the company is fictional. Do not contradict the handbook.

> **Prompt (attendance_and_conduct, added in Milestone 12):** Write an Attendance and Conduct Policy for the
> same fictional company, as a two-page PDF. Add new, non-contradictory detail: working hours and breaks,
> reporting an unplanned absence, overtime and time off in lieu, working remotely (including from abroad),
> public holidays, bereavement leave, mandatory training, and the conduct and disciplinary steps. Every
> rule must state a concrete number or responsible role. Keep the core hours (10:00–16:00), the 10:00
> absence-reporting deadline and the 3-lateness attendance review identical to the handbook.

## Demo 2: Ship-spares procurement assistant (Harbourline Ship Management)

> **Prompt (spare_parts_catalogue.csv):** Create a spare-parts catalogue CSV for a fictional ship-management
> company with about 25 rows. Columns: part_number, description, equipment, maker, supplier,
> unit_price_usd, lead_time_days, min_order_qty, stock_status, criticality, oem. Cover main engine,
> generator engine, pumps, valves, fuel and lube oil purifiers, the air compressor, electrical and safety
> equipment. Use invented makers (Nordvik Diesel, Aurora Pumps, Vectra Valves, Halcyon Separators,
> Volterra Electric, Strand Compressors, Seaguard) and the four invented suppliers below. Include several
> non-OEM "alternative" parts so that price comparisons and the OEM rules of the procurement policy
> matter.

> **Prompt (supplier_profiles):** Write supplier profiles for four invented suppliers: Baltic Marine Supply AS
> (Gdansk), Coral Coast Engineering Pte Ltd (Singapore), Meridian Spares Trading LLC (Dubai) and Kestrel
> Marine Parts Ltd (Rotterdam). For each: specialisation and the makers it is authorised for, approval
> status, payment terms, delivery ports and delivery time, warranty, the last audit rating, minimum order
> value and any special service. Make at least one supplier explicitly not approved for critical parts.

> **Prompt (procurement_policy):** Write a procurement policy (PDF) for the same company with numbered
> sections: scope, approval thresholds by order value, quotation requirements, critical and OEM parts,
> certification, emergency purchases, lead-time planning, payment terms, and onboard stock levels. Use
> concrete USD thresholds, roles and day counts, consistent with the catalogue and supplier profiles.

> **Prompt (equipment_notes):** Write short technical maintenance notes (plain text) for the main
> equipment in the catalogue: overhaul intervals in running hours, the minimum onboard spares, and which
> catalogue parts each job consumes. Reference catalogue part numbers exactly.

## Briefs

The factory briefs are the two given in the project specification, verbatim (see each `demo.json`).
