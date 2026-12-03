import sqlite3
import pandas as pd

def import_schedule():
    csv_path = "C:/Users/AZA/Desktop/Terminal/TaskReminderBot/schedule.csv"
    db_path = "C:/Users/AZA/Desktop/Terminal/TaskReminderBot/bot.db"
    
    df = pd.read_csv(csv_path)
    user_id = 5441726257

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    inserted_count = 0
    updated_count = 0

    for _, row in df.iterrows():
        task_id = int(row['ID'])
        remind_date = str(row['Sana (Date)']).strip()
        remind_time = str(row['Vaqt (Time)']).strip()
        priority = str(row['Muhimlik (Priority)']).strip().lower()
        status = str(row['Holat (Status)']).strip().lower()
        title = str(row['Nomi (Title)']).strip()
        
        desc = row["Ta'rif (Description)"]
        desc = str(desc).strip() if pd.notna(desc) else ""
        
        comment = row["Izoh/Sabab (Comment)"]
        comment = str(comment).strip() if pd.notna(comment) else None

        # Check if task already exists with this ID
        cursor.execute("SELECT id FROM tasks WHERE id = ?", (task_id,))
        exists = cursor.fetchone()

        if exists:
            cursor.execute("""
                UPDATE tasks
                SET user_id = ?, title = ?, description = ?, remind_date = ?,
                    remind_time = ?, priority = ?, status = ?, comment = ?
                WHERE id = ?
            """, (user_id, title, desc, remind_date, remind_time, priority, status, comment, task_id))
            updated_count += 1
        else:
            cursor.execute("""
                INSERT INTO tasks (id, user_id, title, description, remind_date, remind_time, priority, is_nagging, status, comment)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """, (task_id, user_id, title, desc, remind_date, remind_time, priority, status, comment))
            inserted_count += 1

    conn.commit()
    conn.close()

    print(f"Baza yangilandi! Qo'shildi: {inserted_count}, Yangilandi: {updated_count}, Jami: {len(df)}")

if __name__ == "__main__":
    import_schedule()
