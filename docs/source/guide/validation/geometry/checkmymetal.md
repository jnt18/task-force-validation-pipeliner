# `checkmymetal`: metal sites

*Open source, with no licensed counterpart: the original pipeline also used open-source tools or a web service for this check.*

**Applies to:** models with metal or other ion sites · **Needs:** network
· **Output:** `validation/checkmymetal/`

## What it checks

Metal ions are easily misidentified. In coronavirus structures, the task
force found water modelled as magnesium, chloride as zinc, zinc as a
disulphide bond and zinc as polyethylene glycol [1].
CheckMyMetal checks each metal site: its ligands, the coordination geometry,
bond valence, vacancy, and which metals would fit better [2, 3].

## What `tfvp` does

Uses the CheckMyMetal web server (<https://cmm.minorlab.org>), as the task
force did: results the server already holds for the entry are downloaded;
otherwise the PDB ID is submitted and the job awaited. The per-site table
(JSON) and the server's plots are kept, and the table is shown in the
README; the task force saved the results page as PDF.

| Metric | Meaning | Better |
|---|---|---|
| `metal_sites` | Metal sites analysed | — |

Options: `submit` (default `True`: run a job when the server holds no
results), `timeout` (seconds for a job, default 600).

## Terms

CheckMyMetal is a web service of the Minor lab; please cite it [2, 3] and follow the service's terms. `tfvp` sends it only the PDB ID.

## References

1. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
2. Zheng, H. et al. (2017). CheckMyMetal: a macromolecular metal-binding validation tool. *Acta Cryst.* D73, 223–233. <https://doi.org/10.1107/S2059798317001061>
3. Gucwa, M., Bijak, V., Zheng, H., Murzyn, K. & Minor, W. (2024). CheckMyMetal (CMM): validating metal-binding sites in X-ray and cryo-EM data. *IUCrJ* 11, 871–877. <https://doi.org/10.1107/S2052252524007073>
