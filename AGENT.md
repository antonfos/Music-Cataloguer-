# Music Catalog

## Purpose    

The music folder has multiple folders with MP3 and FLAC music files, there are lots of duplicates using up the disk space. The purpose of this app is to :   
User to specify any folder the app can access to search.

1. Catalog all the files in a searchable database (Mongodb). Title, Artist, Album, Year, genre, length, location
2. Standardise the format to MP3 if possible => 192Kbps 
3. Standardise all tags Artist, Title, Album, track, year, Genre and clear any comments
4. Standard File name %artist% - %title%
5. Create a single repository in folder specified by User
6. User decides the original file must be deleted if the file is added to repository 
7. User to decide what to du with duplicates (Add to a folder or delete)

## Requirements    

- Read through all folders extract the tracks, clean up the tag
- Allow the user to scan any local folder path the app can read, not only the configured music root. Inside Docker, the folder must be bind-mounted into the container
- check if the song already exists in the database, if not add to the database
- Great a new folder in the repoitory for each artist
- Add all songs for the artist to the artist folder
- Update the song location in the database
- Add a player to play songs selected from the database
- Allow user to create playlists in the database, these are links only
- Allow the user to export a playlist to a seperate folder 

## Technology

- Python
- Database Mongodb
- User interface To be advised - give me options, web interface, Application interface (GTK)

## Coding standards   

1. Use latest versions of libraries and idiomatic approaches as of today
2. Keep it simple - NEVER over-engineer, ALWAYS simplify, NO unnecessary defensive programming. No extra features - focus on simplicity.
3. Be concise. Keep README informative. IMPORTANT: no emojis ever
4. When hitting issues, always identify root cause before trying a fix. Do not guess. Prove with evidence, then fix the root cause.

## Working documentation   

- All documents for planning and executing this project will be in the Docs/ directory.
- Review all the documents and ask any questions, update the documents with any questions resolved
- Generate a plan in Docs/PLAN.md. Resolved decisions are recorded in the table at the top of that file
- Generate and maintain a Schema.md in Docs/ 

## Testing    
- Always write tests
- Always prove success
 




