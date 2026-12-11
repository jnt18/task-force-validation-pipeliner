"""Open-source steps that check the model's geometry: ``reduce``, ``clashscore``, ``cablam``, ``molprobity``, ``charts``, ``checkmymetal``.

All but ``checkmymetal`` (the CheckMyMetal web server) redo the Phenix
validations of the original pipeline; the licensed ``phenix_*`` steps run
Phenix itself.

The original ``run_xtriage.sh``, ``run_molprobity.sh`` and ``run_cablam.sh``
called ``phenix.xtriage``, ``phenix.molprobity``, ``phenix.clashscore``,
``phenix.reduce``, ``phenix.cablam``, ``rama_chart_pdf`` and ``multichart``.
``data/xtriage.py`` and these modules do the same with the open-source cctbx (``mmtbx``) installed
with this package, using Reduce2/Probe2 where Phenix used the legacy
``reduce``/``probe`` programs. How the numbers compare is documented in
``docs/source/validation/differences.md and each step page``.
"""
