"""Extra fictional demo data, added on top of the base data in seed.py.

`python seed.py` loads it so every page has something realistic to show:
more staff in both departments, Surgery patients, discharged patients, transfer
history, vital-sign trends (normal, medium, high, stale), acknowledged and open
alerts, SOAP notes in every status with review history, and saved handovers.

The automated tests use only the base data (seed.seed without demo=True), so
the numbers they check do not change. tests/test_demo_data.py checks that this
data obeys the same rules the application enforces.

Everything is relative to the time the database is created, so the demo always
looks "live". All people and patients are fictional.
"""

import json
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

from ews import calculate_ews

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

DEMO_USERS = [
    # username,       full name,               role,     department,       active
    ("dr.nasrin",     "Dr. Nasrin Chowdhury",  "Doctor", "Medicine",       True),
    ("dr.kamal",      "Dr. Kamal Uddin",       "Doctor", "Medicine",       True),
    ("dr.shirin",     "Dr. Shirin Ahmed",      "Doctor", "Surgery",        True),
    ("dr.tanvir",     "Dr. Tanvir Hasan",      "Doctor", "Surgery",        True),
    ("dr.habib",      "Dr. Habib Mollah",      "Doctor", "Surgery",        False),
    ("nurse.rina",    "Rina Das",              "Nurse",  "Medicine",       True),
    ("nurse.jamal",   "Jamal Hossain",         "Nurse",  "Surgery",        True),
    ("nurse.parvin",  "Parvin Sultana",        "Nurse",  "Surgery",        True),
    ("admin.faruk",   "Faruk Ahmed",           "Admin",  "Administration", True),
    # Specialist departments: two doctors (so one can review the other's notes) and a nurse.
    ("dr.rafiq",      "Dr. Rafiqul Alam",      "Doctor", "Cardiology",     True),
    ("dr.mehnaz",     "Dr. Mehnaz Kabir",      "Doctor", "Cardiology",     True),
    ("nurse.shapla",  "Shapla Roy",            "Nurse",  "Cardiology",     True),
    ("dr.sumaiya",    "Dr. Sumaiya Haque",     "Doctor", "Paediatrics",    True),
    ("dr.arif",       "Dr. Arif Mahmud",       "Doctor", "Paediatrics",    True),
    ("nurse.mitu",    "Mitu Akter",            "Nurse",  "Paediatrics",    True),
    ("dr.kabir",      "Dr. Kabir Chowdhury",   "Doctor", "Orthopaedics",   True),
    ("dr.nadia",      "Dr. Nadia Sultana",     "Doctor", "Orthopaedics",   True),
    ("nurse.babul",   "Babul Mia",             "Nurse",  "Orthopaedics",   True),
    ("dr.farzana",    "Dr. Farzana Yasmin",    "Doctor", "Gynaecology",    True),
    ("dr.lubna",      "Dr. Lubna Akter",       "Doctor", "Gynaecology",    True),
    ("nurse.rokeya",  "Rokeya Begum",          "Nurse",  "Gynaecology",    True),
    ("dr.tarek",      "Dr. Tarek Aziz",        "Doctor", "Emergency",      True),
    ("dr.sabbir",     "Dr. Sabbir Hossain",    "Doctor", "Emergency",      True),
    ("nurse.joynal",  "Joynal Abedin",         "Nurse",  "Emergency",      True),
]

# Currently admitted. (key, name, age, gender, diagnosis, dept, bed, doctor, admitted h ago, admitted by)
DEMO_PATIENTS = [
    ("karim",   "F. Karim",   54, "Female", "Asthma exacerbation",                 "Medicine", "B02", "dr.kamal",   30, "nurse.sadia"),
    ("hrahman", "H. Rahman",  80, "Male",   "Sepsis, suspected chest source",      "Medicine", "B05", "dr.nasrin",  12, "nurse.rina"),
    ("lakter",  "L. Akter",   28, "Female", "Iron-deficiency anaemia",             "Medicine", "B09", "dr.farhana", 70, "admin.tahmina"),
    ("barua",   "P. Barua",   66, "Male",   "Ischaemic stroke, left-sided weakness", "Medicine", "B16", "dr.anwar", 20, "nurse.rina"),
    ("mislam",  "M. Islam",   42, "Male",   "Appendicectomy, post-op day 1",       "Surgery",  "S01", "dr.tanvir",  26, "nurse.jamal"),
    ("khatun",  "S. Khatun",  58, "Female", "Laparoscopic cholecystectomy, day 2", "Surgery",  "S03", "dr.shirin",  50, "nurse.jamal"),
    ("ahossain", "A. Hossain", 35, "Male",  "Fractured femur, post-op",            "Surgery",  "S04", "dr.imran",   40, "nurse.parvin"),
    ("rbegum",  "R. Begum",   71, "Female", "Small bowel obstruction",             "Surgery",  "S07", "dr.shirin",   8, "nurse.parvin"),
    ("droy",    "D. Roy",     23, "Male",   "Forearm laceration repair, observation", "Surgery", "S10", "dr.tanvir",  5, "nurse.jamal"),
    ("sarkar",  "N. Sarkar",  62, "Male",   "Inguinal hernia repair, day 1",       "Surgery",  "S12", "dr.imran",   20, "admin.faruk"),
    ("akarim",  "A. Karim",   64, "Male",   "NSTEMI (heart attack)",               "Cardiology", "C01", "dr.rafiq",  30, "nurse.shapla"),
    ("sparvin", "S. Parvin",  71, "Female", "Atrial fibrillation, fast rate",      "Cardiology", "C02", "dr.mehnaz", 10, "nurse.shapla"),
    ("mhasan",  "M. Hasan",   58, "Male",   "Heart failure, reduced ejection fraction", "Cardiology", "C04", "dr.rafiq", 50, "admin.tahmina"),
    ("rdas",    "R. Das",     49, "Female", "Chest pain under observation",        "Cardiology", "C07", "dr.mehnaz",  6, "nurse.shapla"),
    ("rislam",  "R. Islam",   10, "Male",   "Community-acquired pneumonia",        "Paediatrics", "P01", "dr.sumaiya", 28, "nurse.mitu"),
    ("tahmed",  "T. Ahmed",   12, "Female", "Acute asthma attack",                 "Paediatrics", "P03", "dr.arif",     9, "nurse.mitu"),
    ("smondal", "S. Mondal",  14, "Male",   "Dengue fever",                        "Paediatrics", "P05", "dr.sumaiya", 40, "nurse.mitu"),
    ("abegum",  "A. Begum",    9, "Female", "Gastroenteritis with dehydration",    "Paediatrics", "P08", "dr.arif",    16, "admin.faruk"),
    ("hali",    "H. Ali",     78, "Male",   "Fractured neck of femur",             "Orthopaedics", "O01", "dr.kabir", 36, "nurse.babul"),
    ("rkhatun", "R. Khatun",  45, "Female", "Total knee replacement, day 1",       "Orthopaedics", "O02", "dr.nadia", 22, "nurse.babul"),
    ("jroy",    "J. Roy",     30, "Male",   "Tibial fracture, post-op",            "Orthopaedics", "O05", "dr.kabir", 60, "nurse.babul"),
    ("nakter",  "N. Akter",   29, "Female", "Pre-eclampsia, 34 weeks pregnant",    "Gynaecology", "G01", "dr.farzana", 20, "nurse.rokeya"),
    ("srani",   "S. Rani",    41, "Female", "Abdominal hysterectomy, day 2",       "Gynaecology", "G03", "dr.lubna",   48, "nurse.rokeya"),
    ("fkhan",   "F. Khan",    24, "Female", "Hyperemesis gravidarum",              "Gynaecology", "G06", "dr.lubna",   14, "nurse.rokeya"),
    ("kuddin",  "K. Uddin",   52, "Male",   "Road traffic accident, observation",  "Emergency", "E01", "dr.tarek",    4, "nurse.joynal"),
    ("makter",  "M. Akter",   33, "Female", "Severe acute asthma",                 "Emergency", "E02", "dr.sabbir",   2, "nurse.joynal"),
    ("bsarkar", "B. Sarkar",  67, "Male",   "Suspected stroke, awaiting transfer", "Emergency", "E04", "dr.tarek",    3, "nurse.joynal"),
]

# Discharged history. (key, name, age, gender, diagnosis, dept, bed, doctor, admitted h, discharged h, by)
DEMO_DISCHARGED = [
    ("zahmed", "Z. Ahmed",  47, "Male",   "Viral fever",                 "Medicine", "B04", "dr.farhana", 120, 50, "nurse.sadia"),
    ("nahar",  "K. Nahar",  36, "Female", "Acute gastritis",             "Medicine", "B07", "dr.kamal",    96, 30, "nurse.rina"),
    ("mondal", "B. Mondal", 50, "Male",   "Laparoscopic hernia repair",  "Surgery",  "S02", "dr.imran",   100, 40, "nurse.jamal"),
    ("kpaul",  "K. Paul",   66, "Male",   "Unstable angina",             "Cardiology", "C03", "dr.rafiq",  110, 20, "nurse.shapla"),
    ("lmia",   "L. Mia",    11, "Female", "Viral fever",                 "Paediatrics", "P02", "dr.arif",   70, 26, "nurse.mitu"),
    ("paul",   "T. Paul",   29, "Female", "Appendicectomy",              "Surgery",  "S05", "dr.tanvir",  140, 60, "nurse.parvin"),
]

# (patient key, from bed, to bed, hours ago, by)
DEMO_TRANSFERS = [
    ("hrahman",  "B10", "B05", 6,  "nurse.rina"),
    ("ahossain", "S08", "S04", 30, "nurse.parvin"),
]

# Reading templates -> (temp, pulse, systolic, diastolic, spo2, resp rate)
NORMAL = (36.8, 78, 122, 78, 97, 16)    # EWS 0
MILD = (37.6, 96, 118, 74, 95, 20)      # EWS 2
MEDIUM = (38.2, 104, 106, 68, 94, 22)   # EWS 6
HIGH = (38.4, 112, 104, 66, 93, 22)     # EWS 8
SEVERE = (38.9, 118, 94, 58, 92, 26)    # EWS 10

# (vital key or None, patient key, hours ago, reading, nurse). Keys are used by acknowledgements.
# Base patients are referred to by bed (B01...), demo patients by their key.
DEMO_VITALS = [
    (None, "B01", 20, (37.1, 84, 138, 86, 96, 18), "nurse.sadia"),
    (None, "B01", 4, (36.9, 80, 132, 84, 97, 16), "nurse.rina"),
    (None, "B03", 9, MILD, "nurse.rina"),
    (None, "B06", 11, (36.7, 92, 168, 102, 97, 17), "nurse.rina"),
    (None, "B08", 22, (37.9, 102, 108, 66, 96, 19), "nurse.sadia"),
    (None, "B08", 3, (37.2, 88, 118, 74, 97, 16), "nurse.rina"),
    (None, "B13", 5, (37.4, 90, 124, 80, 97, 18), "nurse.rina"),
    (None, "B15", 16, (36.6, 98, 112, 70, 94, 21), "nurse.sadia"),
    (None, "B15", 2, MEDIUM, "nurse.rina"),
    ("sen_high", "B18", 6, (38.6, 114, 104, 64, 94, 22), "nurse.sadia"),
    (None, "B18", 2, MILD, "nurse.rina"),
    (None, "karim", 26, (37.0, 104, 126, 80, 92, 24), "nurse.sadia"),
    (None, "karim", 8, MILD, "nurse.rina"),
    (None, "hrahman", 11, MILD, "nurse.rina"),
    (None, "hrahman", 6, MEDIUM, "nurse.rina"),
    ("rahman_high", "hrahman", 1, SEVERE, "nurse.rina"),
    (None, "lakter", 40, (36.9, 96, 108, 64, 98, 16), "nurse.sadia"),   # last reading > 24 h: stale
    (None, "lakter", 30, (36.8, 92, 110, 66, 98, 16), "nurse.sadia"),
    (None, "barua", 18, (37.3, 86, 172, 96, 96, 18), "nurse.rina"),
    (None, "barua", 3, (37.1, 82, 158, 90, 96, 17), "nurse.rina"),
    ("islam_high", "mislam", 20, HIGH, "nurse.jamal"),
    (None, "mislam", 12, MILD, "nurse.jamal"),
    (None, "mislam", 2, NORMAL, "nurse.parvin"),
    (None, "khatun", 28, NORMAL, "nurse.jamal"),
    (None, "khatun", 4, (37.0, 82, 124, 78, 97, 16), "nurse.parvin"),
    (None, "ahossain", 14, (37.8, 100, 116, 72, 96, 18), "nurse.jamal"),
    (None, "ahossain", 3, (37.4, 92, 120, 76, 97, 17), "nurse.parvin"),
    (None, "rbegum", 7, MEDIUM, "nurse.jamal"),
    ("begum_high", "rbegum", 1.5, HIGH, "nurse.parvin"),
    (None, "droy", 4, NORMAL, "nurse.jamal"),
    (None, "sarkar", 6, (37.2, 88, 134, 84, 96, 16), "nurse.parvin"),
    (None, "zahmed", 70, (38.4, 98, 118, 76, 96, 18), "nurse.sadia"),
    (None, "zahmed", 55, NORMAL, "nurse.sadia"),
    (None, "mondal", 45, NORMAL, "nurse.jamal"),
    # Cardiology
    (None, "akarim", 20, (37.0, 88, 132, 82, 96, 18), "nurse.shapla"),
    (None, "akarim", 3, (36.8, 76, 124, 78, 97, 16), "nurse.shapla"),
    (None, "sparvin", 8, MILD, "nurse.shapla"),
    ("parvin_high", "sparvin", 1, (37.1, 138, 104, 70, 95, 22), "nurse.shapla"),
    (None, "mhasan", 12, (36.6, 98, 108, 68, 93, 22), "nurse.shapla"),
    (None, "mhasan", 2, (36.7, 94, 112, 70, 94, 21), "nurse.shapla"),
    (None, "rdas", 4, NORMAL, "nurse.shapla"),
    # Paediatrics (demo adult-style thresholds; a real children's score would differ)
    (None, "rislam", 18, (38.4, 108, 112, 70, 94, 22), "nurse.mitu"),
    (None, "rislam", 4, (37.6, 96, 114, 72, 96, 20), "nurse.mitu"),
    (None, "tahmed", 6, (37.0, 112, 118, 74, 93, 24), "nurse.mitu"),
    (None, "tahmed", 1, MILD, "nurse.mitu"),
    (None, "smondal", 26, (38.6, 104, 106, 66, 97, 20), "nurse.mitu"),
    (None, "abegum", 5, (37.4, 108, 102, 64, 98, 20), "nurse.mitu"),
    # Orthopaedics
    ("ali_high", "hali", 14, (38.3, 116, 98, 60, 93, 23), "nurse.babul"),
    (None, "hali", 3, (37.9, 104, 100, 62, 95, 21), "nurse.babul"),
    (None, "rkhatun", 6, (37.4, 90, 128, 80, 97, 16), "nurse.babul"),
    (None, "jroy", 30, NORMAL, "nurse.babul"),
    # Gynaecology
    (None, "nakter", 10, (36.9, 92, 162, 108, 97, 18), "nurse.rokeya"),
    (None, "nakter", 2, (36.8, 88, 154, 102, 98, 17), "nurse.rokeya"),
    (None, "srani", 7, (37.5, 92, 118, 74, 96, 18), "nurse.rokeya"),
    (None, "fkhan", 4, (37.0, 104, 98, 62, 98, 18), "nurse.rokeya"),
    # Emergency
    (None, "kuddin", 3, (37.0, 96, 116, 72, 97, 18), "nurse.joynal"),
    ("akter_high", "makter", 0.7, (37.3, 124, 128, 80, 90, 28), "nurse.joynal"),
    (None, "bsarkar", 2, (37.2, 84, 186, 104, 96, 18), "nurse.joynal"),
]

# (vital key, doctor, hours ago)
DEMO_ACKS = [
    ("sen_high", "dr.anwar", 5.5),
    ("islam_high", "dr.tanvir", 19.5),
    ("ali_high", "dr.kabir", 13.5),
]

SOAP = {
    "das": ("Cough improving, less breathless overnight.",
            "Temp 37.6, SpO2 95% on air. Crackles right base reduced.",
            "Community-acquired pneumonia, responding to treatment.",
            "Continue oral antibiotics to complete 7 days. Repeat chest X-ray in 6 weeks."),
    "khan": ("Increasing breathlessness, productive cough.",
             "SpO2 91% on air, RR 25, wheeze throughout.",
             "COPD exacerbation.",
             "Nebulised bronchodilators, oral steroids, antibiotics."),
    "khan2": ("Increasing breathlessness, productive cough.",
              "SpO2 91% on air, RR 25, wheeze throughout.",
              "COPD exacerbation with type 1 respiratory failure.",
              "Controlled oxygen, target SpO2 88-92%. Nebulisers 4-hourly. Repeat ABG in 1 hour."),
    "rahman": ("Confused since this morning per family, poor oral intake.",
               "Temp 38.9, HR 118, BP 94/58, RR 26, SpO2 92%.",
               "Sepsis, likely chest source.",
               "Sepsis bundle: cultures, IV antibiotics, IV fluids, lactate, hourly observations."),
    "barua": ("Weakness of left arm and leg since yesterday, stable today.",
              "BP 158/90. Power 3/5 left side. Swallow screen passed.",
              "Ischaemic stroke, stable.",
              "Antiplatelet therapy, statin, physiotherapy and occupational therapy review."),
    "haque": ("More breathless on lying flat, ankles swollen.",
              "", "", ""),
    "sen": ("Fever for 4 days, body aches.",
            "Temp 38.6, platelets falling, no bleeding.",
            "Dengue fever, critical phase.",
            "Oral fluids, daily platelet count, watch for warning signs."),
    "karim": ("Wheeze and tight chest since yesterday.",
              "SpO2 92%, RR 24, widespread wheeze.",
              "Moderate asthma exacerbation.",
              "Salbutamol nebulisers, oral prednisolone 5 days."),
    "karim2": ("Wheeze and tight chest since yesterday.",
               "SpO2 92%, RR 24, widespread wheeze. Peak flow 55% predicted.",
               "Moderate asthma exacerbation.",
               "Salbutamol nebulisers, oral prednisolone 5 days. Inhaler technique review before discharge."),
    "islam": ("Mild wound pain, tolerating fluids.",
              "Afebrile now, wound clean and dry.",
              "Uncomplicated recovery after appendicectomy.",
              "Diet as tolerated, oral analgesia, plan discharge tomorrow."),
    "begum": ("Abdominal distension and vomiting.",
              "HR 112, BP 104/66, abdomen distended, tinkling bowel sounds.",
              "Small bowel obstruction, deteriorating.",
              "Nil by mouth, NG tube, IV fluids, urgent surgical review for laparotomy."),
    "hossain": ("Pain controlled, no numbness.",
                "Distal pulses present, dressing dry.",
                "Stable after femur fixation.",
                "Physiotherapy, VTE prophylaxis, check X-ray tomorrow."),
    "khatun": ("Comfortable, eating light diet.",
               "Port sites clean, observations normal.",
               "Uneventful recovery after cholecystectomy.",
               "Discharge planning, follow-up in clinic in 2 weeks."),
    "sarkar": ("Some groin discomfort.", "", "", ""),
    "mia": ("Thirsty, passing more urine. No chest pain.",
            "Capillary glucose 16-19 mmol/L. Observations stable.",
            "Type 2 diabetes with poor control, no ketoacidosis.",
            "Adjust insulin, diabetes nurse review, diet advice."),
    "roy": ("Burning on passing urine, lower abdominal pain.",
            "Temp 37.4, suprapubic tenderness, urine dip positive.",
            "Lower urinary tract infection.",
            "Oral antibiotics."),
    "roy2": ("Burning on passing urine, lower abdominal pain.",
             "Temp 37.4, suprapubic tenderness, urine dip positive. Creatinine normal.",
             "Lower urinary tract infection, no signs of pyelonephritis.",
             "Oral nitrofurantoin 5 days guided by culture. Encourage fluids. Review culture result in 48 h."),
    "ali": ("Diarrhoea settling, tolerating oral fluids.",
            "Mildly dry mucosa, HR 88, BP 118/74.",
            "Acute gastroenteritis, improving.",
            "Oral rehydration, stop IV fluids, plan discharge tomorrow if eating."),
    "nbegum": ("Headache improved, no visual symptoms.",
               "BP 168/102 this morning, down from 196/118 on admission.",
               "Hypertensive urgency, responding to oral treatment.",
               "Continue amlodipine, add second agent if BP stays above 160/100, daily renal function."),
    "droy2": ("Wound comfortable, no bleeding.",
              "Laceration repaired, sutures intact, sensation normal.",
              "Uncomplicated forearm laceration repair.",
              "Discharge with wound care advice, suture removal in 10 days."),
    "khatun2": ("Mild shoulder-tip pain, otherwise well.",
                "Afebrile, abdomen soft, port sites clean.",
                "Normal recovery after cholecystectomy.",
                "Simple analgesia, mobilise, discharge in the morning."),
    "akarim": ("Chest pain settled overnight.",
               "Troponin rising then falling, ECG ST depression resolved.",
               "NSTEMI, stable.",
               "Dual antiplatelet therapy, statin, beta blocker. Angiography on Thursday."),
    "sparvin": ("Palpitations and breathlessness since this morning.",
                "Irregular pulse 138, BP 104/70, SpO2 95%.",
                "Atrial fibrillation with fast ventricular rate.",
                "Rate control with bisoprolol, anticoagulation after bleeding risk check, repeat ECG in 4 h."),
    "mhasan": ("Breathless on walking to the bathroom.",
               "Bibasal crackles, ankle oedema, weight down 1 kg.",
               "Heart failure, improving with diuretics.",
               "Continue IV furosemide, daily weight, renal function and potassium daily."),
    "tahmed": ("Wheezy since last night, using inhaler every hour.",
               "RR 24, SpO2 93%, widespread wheeze, speaking in sentences.",
               "Moderate acute asthma.",
               "Salbutamol nebulisers, oral prednisolone 3 days, review inhaler technique with parents."),
    "smondal": ("Fever settling, appetite returning.",
                "Afebrile 12 h, platelets 98, no bleeding.",
                "Dengue fever, recovery phase.",
                "Oral fluids, daily platelet count, discharge when platelets rising."),
    "hali": ("Pain in right hip after a fall at home.",
             "Shortened, externally rotated right leg. X-ray: intracapsular fracture.",
             "Fractured neck of femur.",
             "Analgesia, hemiarthroplasty on tomorrow's list, consent with family."),
    "rkhatun": ("Knee pain controlled, slept well.",
                "Wound dry, calf soft, mobilising with frame.",
                "Day 1 after total knee replacement, uncomplicated.",
                "Physiotherapy twice daily, VTE prophylaxis, check X-ray."),
    "nakter": ("Mild headache, no visual disturbance, baby moving well.",
               "BP 162/108, urine protein 2+.",
               "Pre-eclampsia at 34 weeks.",
               "Oral labetalol, 4-hourly BP, bloods, steroid cover for the baby."),
    "nakter2": ("Mild headache, no visual disturbance, baby moving well.",
                "BP 162/108, urine protein 2+. Platelets and liver tests normal.",
                "Pre-eclampsia at 34 weeks, no severe features.",
                "Oral labetalol, 4-hourly BP, bloods twice weekly, steroid cover, plan delivery at 37 weeks."),
    "srani": ("Comfortable, passing urine normally.",
              "Wound clean, abdomen soft.",
              "Day 2 after abdominal hysterectomy.",
              "Remove drain, mobilise, plan discharge tomorrow."),
    "makter": ("Very short of breath, can only say a few words.",
               "RR 28, SpO2 90%, HR 124, quiet chest on the left.",
               "Severe acute asthma.",
               "Oxygen, back-to-back nebulisers, IV hydrocortisone, magnesium, ICU review."),
    "bsarkar": ("Sudden weakness of left arm 2 hours ago.",
                "BP 186/104, power 3/5 left arm, speech normal.",
                "Suspected ischaemic stroke.",
                "Urgent CT head, stroke team, transfer to Medicine stroke bed."),
    "zahmed": ("Fever settled, eating well.",
               "Afebrile 24 h, observations normal.",
               "Viral fever, resolved.",
               "Discharge home with advice."),
}

# (patient key, author, soap key, created h ago, final status, submissions/reviews)
# history items: ("submit", hours) or ("review", reviewer, decision, comment, hours) or ("edit", soap key, hours)
DEMO_NOTES = [
    ("B03", "dr.farhana", "das", 24, [("submit", 22), ("review", "dr.anwar", "Approved", "Agree, good plan.", 20)]),
    ("hrahman", "dr.kamal", "rahman", 1.5, [("submit", 1)]),
    ("B11", "dr.farhana", "khan", 6, [("submit", 5),
                                      ("review", "dr.anwar", "Returned",
                                       "Please add the oxygen target and the repeat ABG plan.", 3)]),
    ("barua", "dr.anwar", "barua", 3, [("submit", 2)]),
    ("B15", "dr.kamal", "haque", 1, []),
    ("B18", "dr.farhana", "sen", 7, [("submit", 6.5), ("review", "dr.nasrin", "Approved", "", 6)]),
    ("karim", "dr.kamal", "karim", 32, [("submit", 31),
                                        ("review", "dr.nasrin", "Returned", "Please document peak flow.", 30),
                                        ("edit", "karim2", 27), ("submit", 26),
                                        ("review", "dr.anwar", "Approved", "", 24)]),
    ("mislam", "dr.imran", "islam", 20, [("submit", 19), ("review", "dr.tanvir", "Approved", "", 18)]),
    ("rbegum", "dr.tanvir", "begum", 1.2, [("submit", 1)]),
    ("ahossain", "dr.imran", "hossain", 4, [("submit", 3)]),
    ("khatun", "dr.tanvir", "khatun", 32, [("submit", 31), ("review", "dr.shirin", "Approved", "", 30)]),
    ("sarkar", "dr.imran", "sarkar", 2, []),
    ("zahmed", "dr.farhana", "zahmed", 62, [("submit", 61), ("review", "dr.anwar", "Approved", "", 60)]),
    # More notes waiting for review, with different waiting times (some over 12 h).
    ("B01", "dr.farhana", "mia", 15, [("submit", 14)]),
    ("B13", "dr.farhana", "roy", 20, [("submit", 19),
                                      ("review", "dr.anwar", "Returned",
                                       "Please name the antibiotic and duration, and say when to review the culture.", 16),
                                      ("edit", "roy2", 4), ("submit", 3.5)]),
    ("B08", "dr.farhana", "ali", 1, [("submit", 0.5)]),
    ("B06", "dr.kamal", "nbegum", 7, [("submit", 6)]),
    ("droy", "dr.imran", "droy2", 2.5, [("submit", 2)]),
    ("khatun", "dr.imran", "khatun2", 9, [("submit", 8)]),
    # Specialist departments: junior writes, senior of the same department reviews.
    ("akarim", "dr.mehnaz", "akarim", 18, [("submit", 17), ("review", "dr.rafiq", "Approved", "Agree.", 15)]),
    ("sparvin", "dr.mehnaz", "sparvin", 1, [("submit", 0.8)]),
    ("mhasan", "dr.rafiq", "mhasan", 3, []),
    ("tahmed", "dr.arif", "tahmed", 5, [("submit", 4.5)]),
    ("smondal", "dr.arif", "smondal", 20, [("submit", 19), ("review", "dr.sumaiya", "Approved", "", 17)]),
    ("hali", "dr.nadia", "hali", 30, [("submit", 29), ("review", "dr.kabir", "Approved", "", 27)]),
    ("rkhatun", "dr.nadia", "rkhatun", 5, [("submit", 4)]),
    ("nakter", "dr.lubna", "nakter", 16, [("submit", 15),
                                         ("review", "dr.farzana", "Returned",
                                          "Please add the blood test plan and the planned delivery date.", 12),
                                         ("edit", "nakter2", 6), ("submit", 5.5)]),
    ("srani", "dr.lubna", "srani", 26, [("submit", 25), ("review", "dr.farzana", "Approved", "", 23)]),
    ("makter", "dr.sabbir", "makter", 0.6, [("submit", 0.5)]),
    ("bsarkar", "dr.sabbir", "bsarkar", 2, [("submit", 1.8)]),
]

# (department, nurse, hours ago). The shift name follows the local clock time of the handover.
DEMO_HANDOVERS = [
    ("Medicine", "nurse.sadia", 46),
    ("Medicine", "nurse.rina", 38),
    ("Medicine", "nurse.sadia", 30),
    ("Medicine", "nurse.rina", 22),
    ("Medicine", "nurse.sadia", 14),
    ("Medicine", "nurse.rina", 6),
    ("Surgery", "nurse.jamal", 34),
    ("Surgery", "nurse.parvin", 22),
    ("Surgery", "nurse.jamal", 10),
    ("Surgery", "nurse.parvin", 2),
    ("Cardiology", "nurse.shapla", 12),
    ("Cardiology", "nurse.shapla", 4),
    ("Paediatrics", "nurse.mitu", 8),
    ("Orthopaedics", "nurse.babul", 9),
    ("Gynaecology", "nurse.rokeya", 7),
    ("Emergency", "nurse.joynal", 1),
]


def shift_at(moment):
    """Morning 06-14, Evening 14-22, Night 22-06, in the computer's local time."""
    hour = moment.astimezone().hour
    return "Morning" if 6 <= hour < 14 else "Evening" if 14 <= hour < 22 else "Night"


def add_demo_data(conn, user_ids, base_patient_ids, password):
    now = datetime.now(timezone.utc).replace(microsecond=0)

    def ago(hours):
        return (now - timedelta(hours=hours)).strftime(TIME_FORMAT)

    users = dict(user_ids)
    for username, full_name, role, department, active in DEMO_USERS:
        cursor = conn.execute(
            """INSERT INTO users (username, password_hash, full_name, role, department, is_active)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
            (username, generate_password_hash(password), full_name, role, department, int(active)),
        )
        users[username] = cursor.fetchone()["id"]

    patients = dict(base_patient_ids)  # base patients keyed by bed
    for key, name, age, gender, diagnosis, dept, bed, doctor, admitted_h, by in DEMO_PATIENTS:
        cursor = conn.execute(
            """INSERT INTO patients (full_name, age, gender, diagnosis, department, bed_id,
                                     attending_doctor_id, admitted_at, admitted_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (name, age, gender, diagnosis, dept, bed, users[doctor], ago(admitted_h), users[by]),
        )
        patients[key] = cursor.fetchone()["id"]

    for key, name, age, gender, diagnosis, dept, bed, doctor, admitted_h, discharged_h, by in DEMO_DISCHARGED:
        cursor = conn.execute(
            """INSERT INTO patients (full_name, age, gender, diagnosis, department, bed_id,
                                     attending_doctor_id, admitted_at, admitted_by,
                                     status, discharged_at, discharged_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'Discharged', %s, %s) RETURNING id""",
            (name, age, gender, diagnosis, dept, bed, users[doctor], ago(admitted_h), users[by],
             ago(discharged_h), users[by]),
        )
        patients[key] = cursor.fetchone()["id"]

    for key, from_bed, to_bed, hours, by in DEMO_TRANSFERS:
        conn.execute(
            """INSERT INTO transfers (patient_id, from_bed_id, to_bed_id, transferred_by, transferred_at)
               VALUES (%s, %s, %s, %s, %s)""",
            (patients[key], from_bed, to_bed, users[by], ago(hours)),
        )

    vital_ids = {}
    for vital_key, patient_key, hours, reading, nurse in DEMO_VITALS:
        temp, pulse, systolic, diastolic, spo2, resp = reading
        cursor = conn.execute(
            """INSERT INTO vitals (patient_id, temperature, pulse, systolic, diastolic, spo2,
                                   resp_rate, ews, recorded_by, recorded_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (patients[patient_key], temp, pulse, systolic, diastolic, spo2, resp,
             calculate_ews(temp, pulse, systolic, spo2, resp), users[nurse], ago(hours)),
        )
        if vital_key:
            vital_ids[vital_key] = cursor.fetchone()["id"]

    for vital_key, doctor, hours in DEMO_ACKS:
        conn.execute(
            "INSERT INTO alert_acks (vital_id, doctor_id, acknowledged_at) VALUES (%s, %s, %s)",
            (vital_ids[vital_key], users[doctor], ago(hours)),
        )

    for patient_key, author, soap_key, created_h, history in DEMO_NOTES:
        s, o, a, p = SOAP[soap_key]
        status, updated, submitted = "Draft", ago(created_h), None
        cursor = conn.execute(
            """INSERT INTO soap_notes (patient_id, author_id, subjective, objective, assessment, plan,
                                       status, created_at, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, 'Draft', %s, %s) RETURNING id""",
            (patients[patient_key], users[author], s, o, a, p, updated, updated),
        )
        note_id = cursor.fetchone()["id"]
        for step in history:
            if step[0] == "submit":
                status, updated, submitted = "Submitted", ago(step[1]), ago(step[1])
            elif step[0] == "edit":
                s, o, a, p = SOAP[step[1]]
                status, updated = "Draft", ago(step[2])
                conn.execute(
                    "UPDATE soap_notes SET subjective = %s, objective = %s, assessment = %s, plan = %s WHERE id = %s",
                    (s, o, a, p, note_id),
                )
            else:
                _, reviewer, decision, comment, hours = step
                conn.execute(
                    """INSERT INTO note_reviews (note_id, reviewer_id, decision, comment, reviewed_at)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (note_id, users[reviewer], decision, comment, ago(hours)),
                )
                status, updated = decision, ago(hours)
        conn.execute(
            "UPDATE soap_notes SET status = %s, updated_at = %s, submitted_at = %s WHERE id = %s",
            (status, updated, submitted, note_id),
        )

    # Saved handovers, built "as of" their own time from the data above.
    from handovers import build_snapshot  # imported here: it pulls in the Flask app modules

    for department, nurse, hours in DEMO_HANDOVERS:
        moment = now - timedelta(hours=hours)
        shift = shift_at(moment)
        snapshot = build_snapshot(department, moment, db=conn)
        conn.execute(
            """INSERT INTO handovers (department, shift, created_by, created_at, snapshot_json)
               VALUES (%s, %s, %s, %s, %s)""",
            (department, shift, users[nurse], snapshot["generated_at"], json.dumps(snapshot)),
        )

    return users, patients
