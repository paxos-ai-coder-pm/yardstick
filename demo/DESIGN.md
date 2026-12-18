# Yardstick demo

## Brief
Give engineering leads an interactive way to compare how often agent teams finish the same tasks, how long it takes and what it costs. Retain all seven English workspace views, CSV export, in-browser simulations and the calculator. The existing demo data and prices are illustrative. No live inference or accounts. Reuse the static HTML, CSS, JavaScript, SVG, Geist and local Lucide library to keep this small. The owner supplied a tape-measure illustration and wordmark.

## Directions considered

Scores use originality, fit, feasibility and portability in that order, on a five-point scale. Low portability is desirable.

- Name. Use the tape on the supplied Yardstick mark to measure performance across trials. Scrub the notches to lock the graph and numbers to one experiment. A calm, precise instrument, with the gold trace across a navy dial as the key frame. 5 / 5 / 5 / 1.
- Material. Each attempted task leaves a colored dot on a test sheet. Brush a cluster to inspect a failure. Curious and tactile, with the pattern of 1,235 outcomes as the key frame. 4 / 4 / 4 / 3.
- Process. Split the page between two agent teams running identical tasks. Pin a task to synchronize the traces on each side. Competitive, with eight roles against one in the key frame. 4 / 4 / 3 / 2.

The measuring tape connects the name, artwork and comparison directly, with no need for a second configuration.

## Concept card
**Idea** Measure how agent teams perform one experiment at a time.

**Metaphor** The yellow tape on the supplied mark becomes the calibrated axis of the chart.

**Signature** An indexed cursor snaps between experiments, driving both curves, the exact readings and the experiment record from one position. Touch, pointer and keyboard operate the same scale.

**Emotion** Clarity and curiosity.

**Motion** Slide into alignment and lock. Quiet at rest so people can read stable measurements.

**Screenshot** Bright gold and mint readings on an ink field above a compact ranked model list and a segmented failure dial.

## System

- Ground #f4f6f7, ink #101a2b, secondary #525e6c, line #dfe4e7, tape #ffcf26, reference #39d6bd. Dark mode uses the same gold tick on deeper ink.
- Local Geist variable from the existing site. Tabular data, tight large numbers at 3 to 5 rem with -0.065em tracking and single leading. Headings 1.15 to 2.45 rem, -0.035em. Body 1rem with 1.5 leading. Utility type 0.8 to 0.94rem.
- 12 columns inside a centered 1344px measure. 20px gutter, 4 columns on phones. Left edges align to the wordmark, chart and tables. Internal 8px rhythm. Rounded edges follow the tape spool with an 18px outer radius and smaller controls.
- GSAP power3 easing for chart readout and page changes, 160 to 380ms. Preserve native scroll for tables and keyboard. Disable motion under reduced motion. No idle animation, loading sequence or graphics engine.
- Replace the interchangeable KPI card grid with one instrument and a linked scale. Use the mark and real quantities in place of ornamental graphics. Keep long metadata in the drill-down.

```
[ tape + name | seven destinations           | theme / help ]
[ view title / simulation           filters / export / new ]
[ reading     | lines with one shared cursor               ]
[ comparisons | calibrated experiment axis                 ]
[ ranked model measurements          | failure dial / key  ]
[ history with task outcomes and cost                      ]
[ data origin                                   demo help  ]

[ mobile brand                    menu ]
[ title and actions                    ]
[ reading and compact scale            ]
[ touch plot and experiment controls   ]
[ model rows, then failure dial        ]
[ experiment summaries                 ]

[ inner title                   tools  ]
[ searchable ledger / interactive rows ]
[ focused detail dialog                ]
[ calculator inputs | projections      ]
[ missing reading   | return to data   ]
```

## Second design pass
The brief is to make the live, public, simulation-only dashboard easier to explore with the supplied Gemini tape and wordmark. Retain the existing static stack for quick loading and local calculations.

| Direction | Subject and anchor | Signature, emotion and key frame | Originality / Fit / Feasibility / Portability |
| --- | --- | --- | --- |
| Tape scale | The named unit of measure and yellow roll identify each experiment on one shared ruler. | Snap the gold index to a trial and compare actual outcomes. Precise. A chart turns into a series of measuring marks without losing the selected trial. | 5 / 5 / 5 / 1 |
| Run record | Each attempt leaves an impression on a report. | Expand a printed group of marks to inspect an error, with the 1,235 impressions as the key frame. Curious. | 4 / 4 / 4 / 3 |
| Paired trial | Every arm competes on the same tasks. | Change the two sample arms on a matching scale. Decisive. One view shows the price of two extra passes. | 4 / 5 / 4 / 2 |

Keep the measuring tape because it links the supplied logo directly to how a visitor selects data. Add the matched comparison from the third idea. Inherit the palette, font, native scroll, motion and stillness decisions above. Replace decorative chart furniture with gold graduations, legible values and a pointer that travels between views. Finances use a two-track cost ruler. Native motion preferences remain authoritative.

```
[ logo       experiment navigation       tools ]
[ reading | line or bar series on a common tape ]
[ trial title        baseline and comparison ]
[ cost difference    pass difference   time ]
[ models and failures or experiment register ]

[ budget inputs        comparison ruler ]
[ data table with full numeric precision ]
```
