"""Load the OCEL 2.0 file with PM4Py and print basic counts.

    pip install pm4py
    python load_pm4py.py modeler.ocel.sqlite
"""
import sys

import pm4py

ocel = pm4py.read_ocel2_sqlite(sys.argv[1])
print("events", len(ocel.events), "objects", len(ocel.objects), "event-object links", len(ocel.relations))
print("objects by type", ocel.objects["ocel:type"].value_counts().to_dict())
print("most frequent activities", ocel.events["ocel:activity"].value_counts().head(5).to_dict())
