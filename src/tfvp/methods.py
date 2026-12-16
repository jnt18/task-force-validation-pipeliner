"""Experimental methods as RCSB names them (``entry.method``; several are joined with "; ").

Both stages use them: file types download structure factors only for
diffraction entries and maps only for cryo-EM entries, and steps limit
themselves with ``applies_to = DIFFRACTION_METHODS`` or ``(EM_METHOD,)``.
"""

EM_METHOD = "ELECTRON MICROSCOPY"
#: Methods whose deposited data are structure factors (reflections).
DIFFRACTION_METHODS = ("X-RAY DIFFRACTION", "NEUTRON DIFFRACTION", "ELECTRON CRYSTALLOGRAPHY", "FIBER DIFFRACTION",
                       "POWDER DIFFRACTION")
