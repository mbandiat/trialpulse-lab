"""Make FAKE enrollment files. No real patient data, ever."""
import argparse, csv, os, random, shutil

HEADER = ["patient_id", "site_id", "trial_id", "enrolled_on", "trial_arm", "load_date"]

def write_file(path, site, rows, day, header=HEADER):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        trial = "T123" if int(site) <= 20 else "T456"
        for n in range(rows):
            w.writerow([f"P{site}{n:06d}", site, trial,
                        f"{day[:7]}-{random.randint(1, 28):02d}",
                        random.choice(["A", "B"]), day])

parser = argparse.ArgumentParser()
parser.add_argument("--day", default="2026-11-30")
args = parser.parse_args()
random.seed(7)

landing = f"data/landing/date={args.day}"
drills = "data/drills"
os.makedirs(landing, exist_ok=True)
os.makedirs(drills, exist_ok=True)

for s in range(1, 40):
    site = f"{s:03d}"
    write_file(f"{landing}/site_{site}.csv", site, random.randint(20, 60), args.day)

write_file(f"{drills}/site_040_oversized.csv", "040", 200_000, args.day)
shutil.copy(f"{landing}/site_017.csv", f"{drills}/site_017_retry.csv")
renamed = ["arm" if h == "trial_arm" else h for h in HEADER]
write_file(f"{drills}/site_022_renamed_column.csv", "022", 30, args.day, header=renamed)

print(f"39 normal files in {landing}")
print(f"3 drill files in {drills}")
