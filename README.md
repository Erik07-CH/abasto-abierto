# Abasto Abierto

Abasto Abierto is a research prototype for public pharmacy networks in Mexico. It tracks how much of a prescription remains pending and tests whether an eligible medicine lot could reach the patient's clinic before the deadline. The demo evaluates two public health institutions as separate networks: the Mexican Social Security Institute (IMSS) and the Institute for Social Security and Services for State Workers (ISSSTE).

## Reviewing the work

| Question | Evidence to inspect |
|---|---|
| What has been built for this proposal? | The [synthetic inventory and requests](data/demo.json), [transfer planner](abasto.py), and [allocation tests](tests/test_abasto.py) show how a clinic could act on an unfilled prescription. |
| What changes when clinics plan transfers together? | One additional line receives a proposed transfer with estimated arrival by its deadline. Modeled transport cost rises by 75 Mexican pesos (MXN). Four lines still need a transfer plan. |
| What prior research does the applicant bring? | The [tariff calculation](examples/umbrales_pipeline.py) reconstructs scenario results reported in a separate economics manuscript by Erik Contreras Hernández and Sandra Martínez Hernández. |

The pharmacy example begins after a clinic has recorded unmet demand. Patient reporting, dispensing history, seasonal demand forecasting and live connections to institutional inventory systems are proposed extensions. The snapshot contains 14 pending units across seven prescription lines. Its outputs are transfer proposals, so they cannot establish patient savings or actual dispensing.

The [automated runs](https://github.com/Erik07-CH/abasto-abierto/actions/workflows/reproduce.yml) show the tests and both examples.

## Relationship to Receta Completa

Mexico's [Receta Completa](https://www.imss.gob.mx/node/110100) already receives reports of unfilled prescriptions and follows up with patients. Abasto Abierto works on the next decision:

- Which lot inside the same institution could reach the clinic in time?
- What reserve would remain at the source?
- Why does a request stay pending?

Proposed addition: patients check their outstanding balance and flag an incorrect closure. The rules for resolving disputes have yet to be co-designed.

## Who decides the rules

The choice of objective matters for rural access. Suppose one rural line needs one unit by hour 11 and one urban line needs two units by hour 20. A single lot holds two transferable units and either transfer would arrive at hour 11 at the same cost. Both choices cover one line, so the units tie-break favors the urban request. Patient representatives and pharmacy teams would need to evaluate that priority alongside waiting time and rural access before operational use.

## Proposed roadmap (subject to funding)

| Period | Deliverable |
|---|---|
| Jun–Aug 2027 | Map what happens after a partial fill, with patients and pharmacy staff |
| Sep–Nov 2027 | Test competing requests, expiry dates and rural reserves |
| Dec 2027–Feb 2028 | Build patient and pharmacy workflows on synthetic data |
| Mar–May 2028 | Installable release with documented rules |

## Run the two examples

Use Python 3.12 from this directory. Both examples use the standard library.

```sh
python -m abasto data/demo.json --output build/demo
python examples/umbrales_pipeline.py
python -m unittest discover -s tests -v
```

### Abasto Abierto · Pharmacy transfers

| Step | Output |
|---|---|
| Load and validate the synthetic snapshot | Unique prescription lines and lots, remaining quantities after prior dispensings, route information |
| Check eligible transfers | Match the exact medicine key, check institutional boundaries, arrival deadline, expiration, verified stock, and confirmed routes |
| Compare two policies | Process requests in report order, choosing the eligible lot with the shortest transit time, then compare that plan with a joint assignment on the same snapshot |
| Record the decision | Write a CSV of decisions by prescription line and a JSON comparison with rejected options, source balances, and original backlog |

The sample solver completes a prescription line with stock from one source lot. It then uses the same residual lot balances for the remaining cases. For each lot, its maximum transferable quantity is stock minus commitments and the protected reserve, floored at zero. The optimizer maximizes completed lines, then total units. It breaks remaining ties by modeled transfer cost and transit time. The exact search is bounded to 12 pending lines, 12 lots, and 50,000 distinct states.

| Synthetic result | Nearest eligible lot first | Joint assignment |
|---|---:|---:|
| Pending lines with a proposed on-time transfer | 2 of 7 | 3 of 7 |
| Units proposed | 4 | 9 |
| Modeled cost per set of transfers | MXN 75 | MXN 150 |

The first IMSS request has two units pending. The nearest hub can cover it, but the second request needs all five of that hub's transferable units. The joint assignment uses two units from the farther hub for the first request. It then assigns five units from the nearer hub to the second. Both plans propose a separate two-unit transfer within ISSSTE. The joint assignment spends more on transport in this scenario and offers to complete one additional line.

- `build/demo/comparison.json` records the backlog present before either policy, the reason an option was rejected, and the projected balances after each plan.
- `build/demo/requests.csv` records the proposed quantity, source, estimated arrival, and status. Cases with unverified stock or an unconfirmed route are flagged for review when confirmation could make a transfer feasible.

For R-04, the source lot expires by arrival. For R-07, stock exists but the journey takes too long. Both lines retain their pending balance with status `no_eligible_transfer`. The CSV lists reasons and the JSON records rejected lots. Verification is suggested only when a candidate has sufficient transferable stock after the other assignments in that plan.

All facilities, medicine keys, prescription lines, costs, and times in `data/demo.json` are fictional. Hours are relative to a common clock. The expiration boundary is exclusive and the request deadline is inclusive. Costs are per modeled transfer. Pharmacy staff would verify and authorize transfers and record any subsequent dispensing in an institutional system. The prototype stops at a proposed plan.

### Umbrales críticos · Tariff scenario arithmetic

`examples/umbrales_pipeline.py` reconstructs one analytical calculation from the tables of *Umbrales críticos del proteccionismo*, by Erik Contreras Hernández and Sandra Martínez Hernández. It walks from nominal tariffs to effective exposure, pass-through, changes in export volumes, and weighted contributions to baseline gross domestic product (GDP). It reproduces **−0.36, −1.16, and −2.45 percentage points** in the three modeled scenarios. It also checks the relative **29.3%** decrease between the two reported values of CVaR95 (conditional value at risk, the average loss in the worst 5% of outcomes). The script was written as a separate reconstruction for this portfolio. The original implementation, which combines a dynamic stochastic general equilibrium (DSGE) model with reinforcement learning (RL), and its loss trajectories are separate research materials.

## Uso en español

La primera muestra compara dos formas de asignar lotes a recetas pendientes dentro de las redes públicas del IMSS y del ISSSTE. La segunda reconstruye un cálculo de las tablas de *Umbrales críticos*. Ambas se ejecutan con Python 3.12 y generan resultados que el lector puede verificar con los archivos de este repositorio.
