---
name: database
description: How to find out where an application keeps its data, and look at it without changing anything.
---

# Database

You reach this through a `stores_data_in` edge. The edge's **connection info** names the server, database or
schema that hold this application's data, and how it connects (the name of the environment variable, never its
value).

## How to work
1. Look at the schema before the rows: tables, columns, indexes, sizes.
2. Read only, and small: bound every query with a filter or a limit.
3. Rows can hold personal data or secrets: summarise or count, never paste them into the graph or the chat.
4. Anything that writes or changes the schema is a vendor write: propose it with the exact statement.
5. With no database tool linked, read the application's migrations and data access code instead, and say so.
