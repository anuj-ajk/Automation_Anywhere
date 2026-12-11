UOM_MAP = {
    "kWh (Gross CV)": "kWh",
    "kWh (Net CV)":   "kWh (Net CV)",
    "kWh (net)":      "kWh (net)",
    "kWh":            "kWh",
    "litres":         "litres",
    "tonnes":         "tonnes",
    "cubic metres":   "cubic metres",
    "km":             "km",
    "miles":          "miles",
    "kg":             "kg",
    "GJ":             "GJ",
    "tonne.km":       "tonne.km",
}

# Scope prefix
SCOPE_PREFIX = {
    "Scope 1": "S1",
    "Scope 2": "S2",
    "Scope 3": "S3",
}

# Category group abbreviation used in the reference code
GROUP_ABBREV = {
    "Cooling":                        "C",     # Cold Water -> S2_C_CW_0_KWH (CalculateSummary 'Chilled Water')
    "Electricity":                    "E",
    "Natural_Gas":                    "G",
    "Other_(CNG)":                    "OCNG",
    "Other_(LNG)":                    "OLNG",
    "Other_(LPG)":                    "OLPG",
    "Other_(Other Petroleum Gases)":  "OOPG",
    "Other_Biodiesel":                "OBD1",
    "Other_Biodiesel (from tallow)":      "OBD2",
    "Other_Biodiesel (from used cooking oil)": "OBD3",
    "Other_Bioethanol":               "OBE",
    "Other_Biogas":                    "OBG",
    "Other_Biomethane":               "OBM",
    "Other_Burning Oil":                 "OBO",
    "Other_Coal (domestic)":          "OC1",
    "Other_Coal (electricity generation - home produced coal only)": "OC2",
    "Other_Coal (electricity generation)": "OC3",
    "Other_Coal (industrial)":        "OC4",
    "Other_Coking coal":              "OC5",
    "Other_District heat and steam":  "ODHS",
    "Other_Fuel":                     "OF",
    "Other_Fuel Oil":                 "OFO",
    "Other_Gas Oil":                  "OGO",
    "Other_Grass/straw":              "OGS",
    "Other_Landfill gas":             "OLG",
    "Other_Lubricants":               "OL",
    "Other_Naptha":                   "ON",
    "Other_Onsite heat and steam":    "OOHS",
    "Other_Petroleum coke":           "OPC",
    "Other_Processed fuel oils - distillate oil": "OPFO1",
    "Other_Processed fuel oils - residual oil":   "OPFO2",
    "Other_Refinery miscellaneous":   "ORMISC",
    "Other_Refrigerant":              "OREF",
    "Other_Waste oils":               "OWO",
    "Other_Wood chips":               "OWC",
    "Other_Wood logs":                "OWL",
    "Other_Wood pellets":             "OWP",
    "Purchased_Cooling":              "PC",
    "Purchased_Heat":                 "PH",
    "Vehicles_Air":                   "VAIR",
    "Vehicles_Company Cars":          "VCC",
    "Vehicles_Distribution Vehicles": "VDV",
    "Vehicles_Distribution Vehicles Refrigerated": "VDVR",
    "Vehicles_Grey Fleet":            "VGF",
    "Vehicles_Other":                 "VO",
    "Vehicles_Sea":                   "VSEA",
}

# Category-name abbreviations for the reference code (middle segment)
CATNAME_ABBREV = {
    "Cold Water": "CW",
    "All artics": "ART1",
    "All HGVs": "ART2",
    "All rigids": "ART3",
    "Articulated (>3.5 - 33t)": "ART4",
    "Articulated (>33t)": "ART5",
    "Average (up to 3.5 tonnes)": "ART6",
    "Average car": "CAR",
    "Average Motorbike": "AMB",
    "Aviation spirit": "AS",
    "Aviation turbine fuel": "ATF",
    "Biodiesel": "BD1",
    "Biodiesel (from tallow)": "BD2",
    "Biodiesel (from used cooking oil)": "BD3",
    "Bioethanol": "BE",
    "Biogas": "BG",
    "Biomethane": "BM",
    "Burning oil": "BO",
    "Butane": "B",
    "Carbon dioxide": "REF1",
    "Carbon tetrachloride": "REF2",
    "CFC-11/R11 = trichlorofluoromethane": "REF3",
    "CFC-113": "REF4",
    "CFC-114": "REF5",
    "CFC-115": "REF6",
    "CFC-12/R12 = dichlorodifluoromethane": "REF7",
    "CFC-13": "REF8",
    "Class I (up to 1.305 tonnes)": "CI",
    "Class II (1.305 to 1.74 tonnes)": "CII",
    "Class III (1.74 to 3.5 tonnes)": "CIII",
    "CNG": "CNG",
    "Coal (domestic)": "C1",
    "Coal (electricity generation - home produced coal only)": "C2",
    "Coal (electricity generation)": "C3",
    "Coal (industrial)": "C4",
    "Coking coal": "C5",
    "Diesel (100% mineral diesel)": "D1",
    "Diesel (average biofuel blend)": "D2",
    "Dimethylether": "REF9",
    "District heat and steam": "DHS",
    "Electricity: UK": "EUK",
    "Fuel oil": "FO",
    "Gas oil": "GO",
    "Grass/straw": "GS",
    "Halon-1211": "REF10",
    "Halon-1301": "REF11",
    "Halon-2402": "REF12",
    "HCFC-123": "REF13",
    "HCFC-124": "REF14",
    "HCFC-141b": "REF15",
    "HCFC-142b": "REF16",
    "HCFC-21": "REF17",
    "HCFC-22/R22 = chlorodifluoromethane": "REF18",
    "HCFC-225ca": "REF19",
    "HCFC-225cb": "REF20",
    "HCFE-235da2": "REF21",
    "HFC-125": "REF22",
    "HFC-134": "REF23",
    "HFC-134a": "REF24",
    "HFC-143": "REF25",
    "HFC-143a": "REF26",
    "HFC-152": "REF27",
    "HFC-152a": "REF28",
    "HFC-161": "REF29",
    "HFC-227ea": "REF30",
    "HFC-23": "REF31",
    "HFC-236cb": "REF32",
    "HFC-236ea": "REF33",
    "HFC-236fa": "REF34",
    "HFC-245ca": "REF35",
    "HFC-245fa": "REF36",
    "HFC-32": "REF37",
    "HFC-365mfc": "REF38",
    "HFC-41": "REF39",
    "HFC-43-I0mee": "REF40",
    "HFE-125": "REF41",
    "HFE-134": "REF42",
    "HFE-143a": "REF43",
    "HFE-236ca12 (HG-10)": "REF44",
    "HFE-245cb2": "REF45",
    "HFE-245fa2": "REF46",
    "HFE-254cb2": "REF47",
    "HFE-338pcc13 (HG-01)": "REF48",
    "HFE-347mcc3": "REF49",
    "HFE-347pcf2": "REF50",
    "HFE-356pcc3": "REF51",
    "HFE-43-10pccc124 (H-Galden1040x)": "REF52",
    "HFE-449sl (HFE-7100)": "REF53",
    "HFE-569sf2 (HFE-7200)": "REF54",
    "Landfill gas": "LG",
    "Large car": "LC",
    "Large Motorbike": "LMB",
    "LNG": "LNG",
    "LPG": "LPG",
    "Lubricants": "L",
    "Marine fuel oil": "MFO",
    "Marine gas oil": "MGO",
    "Medium car": "MC",
    "Medium Motorbike": "MMB",
    "Methane": "REF55",
    "Methyl bromide": "REF56",
    "Methyl chloride": "REF57",
    "Methyl chloroform": "REF58",
    "Methylene chloride": "REF59",
    "Naphtha": "N",
    "Natural gas": "NG",
    "Natural gas (100% mineral blend)": "NGMB",
    "Nitrogen trifluoride": "REF60",
    "Nitrous oxide": "REF61",
    "Onsite heat and steam": "OHS",
    "Other petroleum gas": "OPG",
    "Perfluorobutane (PFC-3-1-10)": "REF62",
    "Perfluorocyclobutane (PFC-318)": "REF63",
    "Perfluorocyclopropane": "REF64",
    "Perfluoroethane (PFC-116)": "REF65",
    "Perfluorohexane (PFC-5-1-14)": "REF66",
    "Perfluoromethane (PFC-14)": "REF67",
    "Perfluoropentane (PFC-4-1-12)": "REF68",
    "Perfluoropropane (PFC-218)": "REF69",
    "Petrol (100% mineral petrol)": "PMP",
    "Petrol (average biofuel blend)": "PABB",
    "Petroleum coke": "PC",
    "PFC-9-1-18": "REF70",
    "PFPMIE": "REF71",
    "Processed fuel oils - distillate oil": "PF01",
    "Processed fuel oils - residual oil": "PF02",
    "Propane": "P",
    "Purchased cooling": "PC",
    "R1234yf ": "REF72",
    "R1234ze ": "REF73",
    "R290 = propane": "REF74",
    "R403a": "REF75",
    "R404A": "REF76",
    "R406A": "REF77",
    "R407A": "REF78",
    "R407C": "REF79",
    "R407F": "REF80",
    "R408A": "REF81",
    "R409A": "REF82",
    "R410A": "REF83",
    "R502": "REF84",
    "R507A": "REF85",
    "R508B": "REF86",
    "R600A = isobutane": "REF87",
    "Refinery miscellaneous": "RMISC",
    "Rigid (>17 tonnes)": "R1",
    "Rigid (>3.5 - 7.5 tonnes)": "R2",
    "Rigid (>7.5 tonnes-17 tonnes)": "R3",
    "Small car": "SC",
    "Small Motorbike": "SMB",
    "Sulphur hexafluoride (SF6)": "REF88",
    "Trifluoromethyl sulphur pentafluoride": "REF89",
    "Unknown": "U",
    "Waste oils": "WO",
    "Wood chips": "WC",
    "Wood logs": "WL",
    "Wood pellets": "WP",
    "All artics Refrigerated": "ART1Ref",
    "All HGVs Refrigerated": "ART2Ref",
    "All rigids Refrigerated": "ART3Ref",
    "Articulated (>3.5 - 33t) Refrigerated": "ART4Ref",
    "Articulated (>33t) Refrigerated": "ART5Ref",
    "Rigid (>17 tonnes) Refrigerated": "R1Ref",
    "Rigid (>3.5 - 7.5 tonnes) Refrigerated": "R2Ref",
    "Rigid (>7.5 tonnes-17 tonnes) Refrigerated": "R3Ref"
}

# Sub-category abbreviations used in middle of reference for vehicle by-size rows
SUBCAT_ABBREV = {
    "Average laden": "AL",
    "Average Motorbike Petrol": "AMBP",
    "Average Motorbike Diesel": "AMBD",
    "Average Motorbike Unknown": "AMBU",
    "Battery Electric Vehicle": "BEV",
    "Biodiesel": "BD1",
    "Biodiesel (from tallow)": "BD2",
    "Biodiesel (from used cooking oil)": "BD3",
    "Bioethanol": "BE",
    "Biogas": "BG",
    "Biomethane": "BM",
    "CNG": "CNG",
    "Diesel": "D",
    "District heat and steam": "DHS",
    "Energy - Gross CV": "EGCV",
    "Grass/straw": "GS",
    "Hybrid Petrol": "HYBP",
    "Hybrid Diesel": "HYBD",
    "Hybrid Unknown": "HYBU",
    "kg": "KG",
    "Landfill gas": "LG",
    "Large Motorbike Petrol": "LMBP",
    "Large Motorbike Diesel": "LMBD",
    "Large Motorbike Unknown": "LMBU",
    "LPG": "LPG",
    "Medium Motorbike Petrol": "MMBP",
    "Medium Motorbike Diesel": "MMBD",
    "Medium Motorbike Unknown": "MMBU",
    "Onsite heat and steam": "OHS",
    "Petrol": "P",
    "Plug-in Hybrid Electric Vehicle Petrol": "PHEVP",
    "Plug-in Hybrid Electric Vehicle Diesel": "PHEVD",
    "Plug-in Hybrid Electric Vehicle Unknown": "PHEVU",
    "Plug-in Hybrid Electric Vehicle Electricity": "PHEVE",
    "Purchased cooling": "PC",
    "Small Motorbike Petrol": "SMBP",
    "Small Motorbike Diesel": "SMBD",
    "Small Motorbike Unknown": "SMBU",
    "Tonnes": "T",
    "Unknown": "U",
    "Volume": "V",
    "": "0",
    "Bioethanol": "BE",
    "Biodiesel ME": "BDME",
    "Biomethane (compressed)": "BMC",
    "Biodiesel ME (from used cooking oil)": "BDMECO",
    "Biodiesel ME (from tallow)": "BDMET",
    "Biodiesel HVO": "BDHVO",
    "Biopropane": "BP",
    "Development diesel": "DD",
    "Development petrol": "DP",
    "Off road biodiesel": "ORBD",
    "Biomethane (liquified)": "BML",
    "Methanol (bio)": "MB",
    "Avtur (renewable)": "AR",
    "Other_Biofuel": "OBF",
    "Butane": "B",
    "Propane": "P",
    "R401A": "REF88",
    "R401B": "REF89",
    "R401C": "REF90",
    "R402A": "REF91",
    "R402B": "REF92",
    "R403B": "REF93",
    "R405A": "REF94",
    "R407B": "REF95",
    "R407D": "REF96",
    "R407E": "REF97",
    "R409B": "REF98",
    "R410B": "REF99",
    "R411A": "REF100",
    "R411B": "REF101",
    "R412A": "REF102",
    "R413A": "REF103",
    "R414A": "REF104",
    "R414B": "REF105",
    "R415A": "REF106",
    "R415B": "REF107",
    "R416A": "REF108",
    "R417A": "REF109",
    "R417B": "REF110",
    "R417C": "REF111",
    "R418A": "REF112",
    "R419A": "REF113",
    "R419B": "REF114",
    "R420A": "REF115",
    "R421A": "REF116",
    "R421B": "REF117",
    "R422A": "REF118",
    "R422B": "REF119",
    "R422C": "REF120",
    "R422D": "REF121",
    "R422E": "REF122",
    "R423A": "REF123",
    "R424A": "REF124",
    "R425A": "REF125",
    "R426A": "REF126",
    "R427A": "REF127",
    "R428A": "REF128",
    "R429A": "REF129",
    "R430A": "REF130",
    "R431A": "REF131",
    "R432A": "REF132",
    "R433A": "REF133",
    "R433B": "REF134",
    "R433C": "REF135",
    "R434A": "REF136",
    "R435A": "REF137",
    "R436A": "REF138",
    "R436B": "REF139",
    "R437A": "REF140",
    "R438A": "REF141",
    "R439A": "REF142",
    "R440A": "REF143",
    "R441A": "REF144",
    "R442A": "REF145",
    "R443A": "REF146",
    "R444A": "REF147",
    "R445A": "REF148",
    "R500": "REF149",
    "R501": "REF150",
    "R503": "REF151",
    "R504": "REF152",
    "R505": "REF153",
    "R506": "REF154",
    "R508A": "REF155",
    "R509A": "REF156",
    "R510A": "REF157",
    "R511A": "REF158",
    "R512A": "REF159",
    "R600 = butane": "REF160",
    "R601 = pentane": "REF161",
    "R601A = isopentane": "REF162",
    "R170 = ethane": "REF163",
    "R1270 = propene": "REF164",
    "R1234yf*": "REF165",
    "R1234ze*": "REF166",
    "Total emissions including non-Kyoto products": "",
    "Hybrid": "HYB",
    "Plug-in Hybrid Electric Vehicle": "PHEV",
    "0% Laden": "0%L",
    "50% Laden": "50%L",
    "100% Laden": "100%L"
}

# UOM abbreviations for the reference code (suffix segment)
UOM_ABBREV = {
    "Cost":         "GBP",
    "cubic metres": "M3",
    "GJ":           "GJ",
    "kg":           "KG",
    "km":           "KM",
    "kWh":          "KWH",
    "litres":       "LTR",
    "miles":        "MILE",
    "tonne.km":     "TKM",
    "tonnes":       "T",
    "kWh (Net CV)": "KWHNCV",
    "kWh (net)":      "KWHN",
    "kWh (Gross CV)": "KWHGCV",
}

# Refrigerant sequential numbering (matches target REF1, REF2, ...)
# Ordering verified against Backing Cleaning_2025_Conversion Factors.xlsx
#   → 2024_Cat_Group_Lookup:
#   • Halon-1211/1301/2402 sit immediately after Dimethylether (REF10-12)
#   • PFC-9-1-18 / PFPMIE follow the Perfluoro- entries (REF70-71)
REFRIGERANT_NAMES_ORDERED = [
    "Carbon dioxide", "Carbon tetrachloride",                              # REF1-2
    "CFC-11/R11 = trichlorofluoromethane", "CFC-113", "CFC-114", "CFC-115",  # REF3-6
    "CFC-12/R12 = dichlorodifluoromethane", "CFC-13",                     # REF7-8
    "Dimethylether",                                                        # REF9
    "Halon-1211", "Halon-1301", "Halon-2402",                             # REF10-12
    "HCFC-123", "HCFC-124", "HCFC-141b", "HCFC-142b",                    # REF13-16
    "HCFC-21", "HCFC-22/R22 = chlorodifluoromethane",                    # REF17-18
    "HCFC-225ca", "HCFC-225cb", "HCFE-235da2",                           # REF19-21
    "HFC-125", "HFC-134", "HFC-134a", "HFC-143", "HFC-143a",             # REF22-26
    "HFC-152", "HFC-152a", "HFC-161", "HFC-227ea", "HFC-23",             # REF27-31
    "HFC-236cb", "HFC-236ea", "HFC-236fa", "HFC-245ca", "HFC-245fa",     # REF32-36
    "HFC-32", "HFC-365mfc", "HFC-41", "HFC-43-I0mee",                    # REF37-40
    "HFE-125", "HFE-134", "HFE-143a", "HFE-236ca12 (HG-10)",             # REF41-44
    "HFE-245cb2", "HFE-245fa2", "HFE-254cb2", "HFE-338pcc13 (HG-01)",    # REF45-48
    "HFE-347mcc3", "HFE-347pcf2", "HFE-356pcc3",                         # REF49-51
    "HFE-43-10pccc124 (H-Galden1040x)", "HFE-449sl (HFE-7100)", "HFE-569sf2 (HFE-7200)",  # REF52-54
    "Methane", "Methyl bromide", "Methyl chloride", "Methyl chloroform",   # REF55-58
    "Methylene chloride",                                                   # REF59
    "Nitrogen trifluoride", "Nitrous oxide",                               # REF60-61
    "Perfluorobutane (PFC-3-1-10)", "Perfluorocyclobutane (PFC-318)",     # REF62-63
    "Perfluorocyclopropane", "Perfluoroethane (PFC-116)",                  # REF64-65
    "Perfluorohexane (PFC-5-1-14)", "Perfluoromethane (PFC-14)",           # REF66-67
    "Perfluoropentane (PFC-4-1-12)", "Perfluoropropane (PFC-218)",         # REF68-69
    "PFC-9-1-18", "PFPMIE",                                               # REF70-71
    # Names must match the source Level 3 exactly (DESNZ writes "R1234yf*",
    # "R1234ze*", "R403A"); a mismatch drops the refrigerant without warning.
    "R1234yf*", "R1234ze*",                                                # REF72-73
    "R290 = propane",                                                      # REF74
    "R403A", "R404A", "R406A", "R407A", "R407C", "R407F",                 # REF75-80
    "R408A", "R409A", "R410A",                                             # REF81-83
    "R502", "R507A", "R508B",                                              # REF84-86
    "R600A = isobutane",                                                    # REF87
    "Sulphur hexafluoride (SF6)",                                           # REF88
    "Trifluoromethyl sulphur pentafluoride",                                # REF89
    # --- REF90-145: as seeded in RefOtherFuelUniqueCode (DB is the authority;
    #     do not reorder) ---
    "R401A", "R401B", "R401C", "R402A", "R402B", "R403B",                 # REF90-95
    "R405A", "R407B", "R407D", "R407E", "R410B", "R411A",                 # REF96-101
    "R411B", "R412A", "R413A", "R415A", "R415B", "R416A",                 # REF102-107
    "R417A", "R417B", "R417C", "R418A", "R419A", "R419B",                 # REF108-113
    "R420A", "R421A", "R421B", "R422A", "R422B", "R422C",                 # REF114-119
    "R422D", "R422E", "R423A", "R424A", "R425A", "R426A",                 # REF120-125
    "R427A", "R428A", "R429A", "R430A", "R431A", "R434A",                 # REF126-131
    "R435A", "R437A", "R438A", "R439A", "R440A", "R442A",                 # REF132-137
    "R444A", "R445A", "R500", "R503", "R504", "R508A",                    # REF138-143
    "R509A", "R512A",                                                     # REF144-145
    # --- REF146-166: in DESNZ 2025 but not yet seeded; need RefOtherFuelUniqueCode
    #     and DropdownOtherFuelMapping rows before users can select them ---
    "R409B", "R414A", "R414B", "R432A", "R433A", "R433B",                 # REF146-151
    "R433C", "R436A", "R436B", "R441A", "R443A", "R501",                  # REF152-157
    "R505", "R506", "R510A", "R511A", "R600 = butane", "R601 = pentane",  # REF158-163
    "R601A = isopentane", "R170 = ethane", "R1270 = propene",             # REF164-166
]


# BLOCK A: Fuels – gaseous (Scope 1, Level 1=Fuels, Level 2=Gaseous fuels)
#   → Natural_Gas, Other_(LPG/CNG/LNG/OPG) category groups

GASEOUS_CATEGORY_GROUP = {
    "Natural gas":               "Natural_Gas",
    "Natural gas (100% mineral blend)": "Natural_Gas",
    "LPG":                       "Other_(LPG)",
    "CNG":                       "Other_(CNG)",
    "LNG":                       "Other_(LNG)",
    "Other petroleum gas":       "Other_(Other Petroleum Gases)",
    "Butane":                    "Other_(LPG)",
    "Propane":                   "Other_(LPG)",
}

GASEOUS_SUBCAT_MAP = {
    # UOM → Sub-Category label used in target
    "kWh (Gross CV)": "Energy - Gross CV",
    "kWh (Net CV)":   "Energy - Net CV",
    "litres":         "Volume",
    "cubic metres":   "Volume",
    "tonnes":         "Tonnes",
}


# BLOCK B: Fuels – liquid (Level 2 = Liquid fuels)

LIQUID_FUEL_GROUP = {
    "Burning oil":                           "Other_Fuel",
    "Diesel (100% mineral diesel)":          "Vehicles_Company Cars",   # also VDV, VO
    "Diesel (average biofuel blend)":        "Vehicles_Company Cars",
    "Fuel oil":                              "Other_Fuel",
    "Gas oil":                               "Other_Fuel",
    "Lubricants":                            "Other_Fuel",
    "Marine fuel oil":                       "Vehicles_Sea",
    "Marine gas oil":                        "Vehicles_Sea",
    "Naphtha":                               "Other_Fuel",
    "Petrol (100% mineral petrol)":          "Vehicles_Company Cars",
    "Petrol (average biofuel blend)":        "Vehicles_Company Cars",
    "Processed fuel oils - distillate oil":  "Other_Fuel",
    "Processed fuel oils - residual oil":    "Other_Fuel",
    "Refinery miscellaneous":                "Other_Fuel",
    "Waste oils":                            "Other_Fuel",
    "Aviation spirit":                       "Vehicles_Air",
    "Aviation turbine fuel":                 "Vehicles_Air",
}

LIQUID_SUBCAT_MAP = {
    "kWh (Gross CV)": "Energy - Gross CV",
    "kWh (Net CV)":   "Energy - Net CV",
    "litres":         "Volume",
    "tonnes":         "Tonnes",
}

# BLOCK C: Fuels – solid (Level 2 = Solid fuels) → Other_Fuel
SOLID_FUEL_SUBCAT_MAP = {
    "kWh (Gross CV)": "Energy - Gross CV",
    "kWh (Net CV)":   "Energy - Net CV",
    "tonnes":         "Tonnes",
}

# Block D: Fuels – biofuels (Level 2 = Biofuels) → Other_Biofuel

# Bioenergy > Biofuel (Level 3) → Other_Biofuel, no Sub-Category.
# Codes are S1_OBF_<abbrev>_0_<UOM>, as seeded in RefOtherFuelUniqueCode and
# RefTransportUniqueCode (Biodiesel HVO). The DB is the authority: keep in sync.
BIOFUEL_GROUP = "Other_Biofuel"
GROUP_ABBREV[BIOFUEL_GROUP] = "OBF"
BIOFUEL_CATNAME_ABBREV = {
    "Bioethanol":                           "BETH",
    "Biodiesel ME":                         "BDME",
    "Biodiesel ME (from used cooking oil)": "BDUCO",
    "Biodiesel ME (from tallow)":           "BDT",
    "Biodiesel HVO":                        "BHVO",
    "Biomethane (compressed)":              "BMC",
    "Biomethane (liquified)":               "BML",
    "Biopropane":                           "BPRO",
    "Development diesel":                   "DEVD",
    "Development petrol":                   "DEVP",
    "Off road biodiesel":                   "ORBD",
    "Methanol (bio)":                       "METH",
    "Avtur (renewable)":                    "AVTR",
}

# Fuels the DB also offers under Other Fuel (migration
# 2026-12-10_otherfuel_desnz_2026_fuels): S1_OF_<abbrev>_0_<UOM>. They keep their
# own groups too (Other_(LPG), Vehicles_*, ...) with different codes.
# Level 2 in the source → {Level 3: abbreviation used in the DB code}
OTHER_FUEL_EXTRA_ABBREV = {
    "Gaseous fuels": {
        "Propane":                          "P",
        "Butane":                           "BUT",
        "Natural gas":                      "NG",
        "Natural gas (100% mineral blend)": "NGM",
    },
    "Liquid fuels": {
        "Aviation spirit":                  "AS",
        "Aviation turbine fuel":            "ATF",
        "Diesel (average biofuel blend)":   "DAB",
        "Diesel (100% mineral diesel)":     "DM",
        "Petrol (average biofuel blend)":   "PAB",
        "Petrol (100% mineral petrol)":     "PM",
        "Marine gas oil":                   "MGO",
        "Marine fuel oil":                  "MFO",
    },
}
OTHER_FUEL_EXTRA_UOMS = ["litres", "tonnes", "kWh (Gross CV)"]

# Category-name abbreviations that differ by Category Group. Checked before
# CATNAME_ABBREV, so a name can carry a different code in one group only.
CATNAME_ABBREV_BY_GROUP = {
    BIOFUEL_GROUP: BIOFUEL_CATNAME_ABBREV,
    "Other_Fuel": {k: v for d in OTHER_FUEL_EXTRA_ABBREV.values() for k, v in d.items()},
}

# 1 GJ = 1,000,000 kJ / 3,600 s = 277.778 kWh
KWH_PER_GJ = 277.778

BIOMASS_SUBCAT = {"Grass/straw": "Grass/straw",
                    "Wood chips": "Wood chips",
                    "Wood logs": "Wood logs",
                    "Wood pellets": "Wood pellets"}

# Block E: UK ELEC Electricity → Electricity: UK (Scope 2)
# Source hierarchy: Level 1 = "UK electricity", Level 3 = "Electricity: UK".
ELECTRICITY_LEVEL1  = ["UK electricity"]
ELECTRICITY_CATNAME = ["Electricity: UK"]

# BLOCK F: Heat and steam → Purchased_Heat (Scope 2)

HEAT_STEAM_CAT = ["Heat and steam"]

HEAT_CATNAME = {
    "Onsite heat and steam":   "Onsite heat and steam",
    "District heat and steam": "District heat and steam",
}

# BLOCK I: Vehicles – Scope 1 fuel-type flat blocks
#          (Level 1 = Fuels, liquid fuels: diesel/petrol but mapped to vehicles)
#          PLUS extra rows already captured in BLOCK B above.
#          Here we explicitly build the VCC / VDV / VO fuel blocks.

VEHICLE_FUEL_CATS = {
    "Diesel (average biofuel blend)":  "D2",
    "Diesel (100% mineral diesel)":    "D1",
    "Petrol (average biofuel blend)":  "PABB",
    "Petrol (100% mineral petrol)":    "PMP",
}

VEHICLE_FUEL_SUBCAT_MAP = {
    "kWh (Gross CV)": "Energy - Gross CV",
    "kWh (Net CV)":   "Energy - Net CV",
    "litres":         "Volume",
    "tonnes":         "Tonnes",
}

# BLOCK J: Vehicles – by size (Cars and Motorbikes), Scope 1
#          Source: Level 1 = Passenger vehicles, Level 2 = Cars (by size) / Motorbike

# How source Column Text maps to target Sub-Category for car by-size rows
CAR_COLTEXT_TO_SUBCAT = {
    "Diesel":                            "Diesel",
    "Petrol":                            "Petrol",
    "Hybrid":                            None,     # expanded to Petrol/Diesel/Unknown variants below
    "CNG":                               "CNG",     # included from 2025 (rows with no factor dropped)
    "LPG":                               "LPG",
    "Unknown":                           "Unknown",
    "Plug-in Hybrid Electric Vehicle":   None,     # expanded to P/D/U variants
    "Battery Electric Vehicle":          None,     # Excluded (Status=Exclude or Scope 2 only)
}

# Source has one "Hybrid" row per car size; target splits into Hybrid Petrol / Diesel / Unknown
# Source has one "Plug-in Hybrid Electric Vehicle" row; target splits into PHEV Petrol/Diesel/Unknown
# We replicate by tripling those rows with different Sub-Category labels.

HYBRID_VARIANTS    = ["Hybrid Petrol", "Hybrid Diesel", "Hybrid Unknown"]
PHEV_VARIANTS      = [
    "Plug-in Hybrid Electric Vehicle Petrol",
    "Plug-in Hybrid Electric Vehicle Diesel",
    "Plug-in Hybrid Electric Vehicle Unknown",
]

MOTORBIKE_LEVEL3_TO_CATNAME = {
    "Small":   "Small Motorbike",
    "Medium":  "Medium Motorbike",
    "Large":   "Large Motorbike",
    "Average": "Average Motorbike",
}

MOTORBIKE_SUBCAT_VARIANTS = ["Petrol", "Diesel", "Unknown"]  # 3 sub-rows per size+unit

# BLOCK L: Delivery Vehicles (Vans) – Scope 1
#          Source: Level 1 = Delivery vehicles, Level 2 = Vans

VAN_CLASS_COLTEXT_TO_SUBCAT = {
    "Diesel":                            "Diesel",
    "Petrol":                            "Petrol",
    "Hybrid":                            None,     # not in target for vans
    "Unknown":                           "Unknown",
    "CNG":                               "CNG",
    "LPG":                               "LPG",
    # Scope 1 fuel part (DB code ..._PHEVU_...); electricity part is Scope 2
    "Plug-in Hybrid Electric Vehicle":   "Plug-in Hybrid Electric Vehicle Unknown",
    "Battery Electric Vehicle":          None,      # Scope 2 only
}

# BLOCK M: Delivery Vehicles (HGVs) – Scope 1
#          Source: Level 2 = HGV (all diesel) and HGVs refrigerated (all diesel)
#          2026 renamed these to HGV (non-refrigerated, all diesel) and
#          HGV (refrigerated, all diesel), and "All HGVs/artics/rigids" to
#          "Average (non-)refrigerated HGVs/artics/rigids". Both spellings map
#          to the same output names so Unique Reference codes stay stable.

HGV_LEV2_CAT = [
    "HGV (all diesel)",                    # <= 2025
    "HGVs refrigerated (all diesel)",      # <= 2025
    "HGV (non-refrigerated, all diesel)",  # 2026+
    "HGV (refrigerated, all diesel)",      # 2026+
]

HGV_LADEN_TO_SUBCAT = {
    "0% Laden":     "0% Laden",
    "50% Laden":    "50% Laden",
    "100% Laden":   "100% Laden",
    "Average laden":"Average laden",
}

HGV_CATNAME_MAP = {
    ("HGV (all diesel)",              "All HGVs"):                "All HGVs",
    ("HGV (all diesel)",              "All artics"):              "All artics",
    ("HGV (all diesel)",              "All rigids"):              "All rigids",
    ("HGV (all diesel)",              "Articulated (>3.5 - 33t)"): "Articulated (>3.5 - 33t)",
    ("HGV (all diesel)",              "Articulated (>33t)"):      "Articulated (>33t)",
    ("HGV (all diesel)",              "Rigid (>17 tonnes)"):      "Rigid (>17 tonnes)",
    ("HGV (all diesel)",              "Rigid (>3.5 - 7.5 tonnes)"):  "Rigid (>3.5 - 7.5 tonnes)",
    ("HGV (all diesel)",              "Rigid (>7.5 tonnes-17 tonnes)"):  "Rigid (>7.5 tonnes-17 tonnes)",
    ("HGVs refrigerated (all diesel)","All HGVs"):                "All HGVs Refrigerated",
    ("HGVs refrigerated (all diesel)","All artics"):              "All artics Refrigerated",
    ("HGVs refrigerated (all diesel)","All rigids"):              "All rigids Refrigerated",
    ("HGVs refrigerated (all diesel)","Articulated (>3.5 - 33t)"): "Articulated (>3.5 - 33t) Refrigerated",
    ("HGVs refrigerated (all diesel)","Articulated (>33t)"):      "Articulated (>33t) Refrigerated",
    ("HGVs refrigerated (all diesel)","Rigid (>17 tonnes)"):      "Rigid (>17 tonnes) Refrigerated",
    ("HGVs refrigerated (all diesel)","Rigid (>3.5 - 7.5 tonnes)"):  "Rigid (>3.5 - 7.5 tonnes) Refrigerated",
    ("HGVs refrigerated (all diesel)","Rigid (>7.5 tonnes-17 tonnes)"):  "Rigid (>7.5 tonnes-17 tonnes) Refrigerated",
    # 2026+ labels
    ("HGV (non-refrigerated, all diesel)", "Average non-refrigerated HGVs"):   "All HGVs",
    ("HGV (non-refrigerated, all diesel)", "Average non-refrigerated artics"): "All artics",
    ("HGV (non-refrigerated, all diesel)", "Average non-refrigerated rigids"): "All rigids",
    ("HGV (non-refrigerated, all diesel)", "Articulated (>3.5 - 33t)"):        "Articulated (>3.5 - 33t)",
    ("HGV (non-refrigerated, all diesel)", "Articulated (>33t)"):              "Articulated (>33t)",
    ("HGV (non-refrigerated, all diesel)", "Rigid (>17 tonnes)"):              "Rigid (>17 tonnes)",
    ("HGV (non-refrigerated, all diesel)", "Rigid (>3.5 - 7.5 tonnes)"):       "Rigid (>3.5 - 7.5 tonnes)",
    ("HGV (non-refrigerated, all diesel)", "Rigid (>7.5 tonnes-17 tonnes)"):   "Rigid (>7.5 tonnes-17 tonnes)",
    ("HGV (refrigerated, all diesel)",     "Average refrigerated HGVs"):       "All HGVs Refrigerated",
    ("HGV (refrigerated, all diesel)",     "Average refrigerated artics"):     "All artics Refrigerated",
    ("HGV (refrigerated, all diesel)",     "Average refrigerated rigids"):     "All rigids Refrigerated",
    ("HGV (refrigerated, all diesel)",     "Articulated (>3.5 - 33t)"):        "Articulated (>3.5 - 33t) Refrigerated",
    ("HGV (refrigerated, all diesel)",     "Articulated (>33t)"):              "Articulated (>33t) Refrigerated",
    ("HGV (refrigerated, all diesel)",     "Rigid (>17 tonnes)"):              "Rigid (>17 tonnes) Refrigerated",
    ("HGV (refrigerated, all diesel)",     "Rigid (>3.5 - 7.5 tonnes)"):       "Rigid (>3.5 - 7.5 tonnes) Refrigerated",
    ("HGV (refrigerated, all diesel)",     "Rigid (>7.5 tonnes-17 tonnes)"):   "Rigid (>7.5 tonnes-17 tonnes) Refrigerated",
}

REFRIGERANT_SOURCE_LEVEL2 = [
    "Kyoto protocol products",
    "Montreal protocol products",
    "Fluorinated ethers",
    "Blends",
    "Other products"
]

# BLOCK O: Scope 2 EV rows (Level 1 = UK electricity for EVs)

# Generation factors only. "UK electricity T&D for EVs" is a Scope 3 transmission &
# distribution loss factor: built as Scope 2 it took the same Unique Reference as the
# generation row, and the DB load (unique FactorYear + UniqueReference) kept whichever
# came last. The target (2024 Factors) has no T&D EV rows.
ELECTRIC_VEHICLE_CAT = ["UK electricity for EVs"]

EV_CARS_BY_SIZE = {"Small car", "Medium car", "Large car", "Average car"}

EV_COLTEXT_TO_SUBCAT = {
    "Plug-in Hybrid Electric Vehicle": "Plug-in Hybrid Electric Vehicle Electricity",
    "Battery Electric Vehicle":        "Battery Electric Vehicle",
}

# Block Q: Vehicles_Other – same fuel blocks as VCC but different group

OTHER_VEHICLE_FUELS = [
            "Diesel (average biofuel blend)",
            "Diesel (100% mineral diesel)",
            "Petrol (average biofuel blend)",
            "Petrol (100% mineral petrol)",
            "Gas oil",
        ]

# ---------------------------------------------------------------------------
# SOURCE COVERAGE CHECK
# Source rows (Status == Include) that no block picks up are reported as
# "unmapped" unless they match one of these deliberate exclusions. When a new
# fuel / refrigerant / vehicle type shows up as unmapped, either map it in the
# blocks above or, if it is out of scope, add it here.
# ---------------------------------------------------------------------------
COVERAGE_IGNORE_LEVEL1 = [
    "Business travel- air",
    "Business travel- land",
    "Business travel- sea",
    "Freighting goods",
    "Homeworking",
    "Hotel stay",
    "Managed assets- electricity",
    "Managed assets- vehicles",
    "Material use",
    "SECR kWh UK electricity for EVs",
    "SECR kWh pass & delivery vehs",
    "Transmission and distribution",
    "UK electricity T&D for EVs",
    "WTT- UK electricity",
    "WTT- bioenergy",
    "WTT- business travel- air",
    "WTT- business travel- sea",
    "WTT- delivery vehs & freight",
    "WTT- fuels",
    "WTT- heat and steam",
    "WTT- pass vehs & travel- land",
    "Waste disposal",
    "Water supply",
    "Water treatment",
]

COVERAGE_IGNORE_LEVEL2 = [   # (Level 1, Level 2)
    ("Passenger vehicles",     "Cars (by market segment)"),
    ("UK electricity for EVs", "Cars (by market segment)"),
]

COVERAGE_IGNORE_LEVEL3 = [   # (Level 1, Level 2, Level 3)
]

COVERAGE_IGNORE_COLUMN_TEXT = [   # (Level 1, Column Text)
    # Refrigerants use only the "Total emissions including non-Kyoto products" row
    ("Refrigerant & other", "Emissions including only Kyoto products"),
    ("Refrigerant & other", "Emissions including only non-Kyoto products"),
]
