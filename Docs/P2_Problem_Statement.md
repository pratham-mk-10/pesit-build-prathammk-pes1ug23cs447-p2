# P2. Rider COD cash reconciliation

Data files in this folder: `p2_expected_cod.csv`, `p2_collections.csv`

Riders collect cash or UPI payments for cash-on-delivery shipments. At the end of the day, finance compares what each rider should have collected with what they actually recorded.

Build a small web app that shows a reconciliation report **per rider**: total expected, total collected, the difference, and a list of the specific shipments that don't match, each with the reason.

## Rules

- You have **1** **hour**. Any language, any AI tool.  
- Your solution must **open in a browser** at a local URL. Streamlit or plain Flask are good options, but any stack is fine. One plain page with a table is enough. No marks for styling.  
- Data files must load from your repo folder, not from fixed paths on your laptop.  
- Create a **public GitHub repo** named `pesit-build-<your-name>-<student-id>-p2` and paste its link in the submission form **by 2:45 PM**. Commits after that do not count.  
- Commit as you go: at least **3 commits**, not one upload at the end.  
- This problem is **deliberately incomplete**. Make suitable assumptions and write them down in your SUBMIT.md.  
- Your `SUBMIT.md` must have five short sections: **How to run** (one command plus the exact URL), **Assumptions I made**, **One thing the AI got wrong and how I caught it**, **One bug I hit and how I fixed it**, **What I would do with more time**.

## Words you need

- **Shipment:** one parcel being delivered to a customer. `shipment_id` is its unique ID.  
- **Rider:** the person who delivers the parcel.  
- **COD (cash on delivery):** the customer pays when the parcel arrives, in cash or by UPI. **Prepaid:** the customer has already paid online.