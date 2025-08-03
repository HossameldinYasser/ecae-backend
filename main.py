from fastapi import FastAPI, HTTPException, UploadFile, File, Depends, Form, APIRouter
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, joinedload
from pydantic import BaseModel
from typing import List, Optional
import shutil
import os
import mimetypes
import psycopg2
import bcrypt
from ecae_backend.schemas import ProjectCreate
from ecae_backend.database import engine, Base, SessionLocal
from ecae_backend.models import Project, File as FileModel, User
from ecae_backend import schemas
from ecae_backend.database import get_db
from ecae_backend.schemas import ProjectUpdate

app = FastAPI()
router = APIRouter()

conn = psycopg2.connect(
    host="localhost",
    port="5433",
    database="ecae",
    user="postgres",
    password="123"
)
cursor = conn.cursor()

app.mount("/static", StaticFiles(directory="static"), name="static")

print("creating tables...")
Base.metadata.create_all(bind=engine)
print("done")

@app.get("/", response_class=RedirectResponse)
def root():
    return RedirectResponse(url="/signin")

@app.get("/register", response_class=HTMLResponse)
def register_page():
    with open("static/register.html", "r", encoding="utf-8") as f:
        html_content = f.read()
    return html_content

# ------------------ PROJECT ROUTES ------------------

@app.post("/projects")
def create_project(project: ProjectCreate, db: Session = Depends(get_db)):
    new_project = Project(
        title=project.title,
        type=project.type,
        year=project.year,
        image=project.image,
        description=project.description,
        team=project.team,
        supervisors=project.supervisors,
        user_id=project.user_id # Ensure user_id is handled
    )
    db.add(new_project)
    db.commit()
    db.refresh(new_project)
    return new_project

@router.get("/projects", response_model=List[schemas.ProjectBase])
def get_projects(db: Session = Depends(get_db)):
    projects = (
        db.query(Project)
        .options(joinedload(Project.files), joinedload(Project.user))
        .all()
    )
    return [
        schemas.ProjectBase(
            id=p.id,
            title=p.title,
            type=p.type,
            year=p.year,
            description=p.description,
            team=p.team,
            supervisors=p.supervisors,
            image=p.image,
            files=[schemas.FileBase.from_orm(f) for f in p.files], # Convert FileModel to FileBase schema
            uploader_email=p.user.email if p.user else "Unknown"
        )
        for p in projects
    ]

@router.get("/projects_with_user")
def get_projects_with_user(db: Session = Depends(get_db)):
    projects = db.query(Project).all()
    result = []
    for project in projects:
        result.append({
            "id": project.id,
            "title": project.title,
            "type": project.type,
            "year": project.year,
            "image": project.image,
            "description": project.description,
            "team": project.team,
            "supervisors": project.supervisors,
            "user_name": project.user.name if project.user else None,
        })
    return result

@app.put("/projects/{project_id}")
async def update_project(project_id: int, project: ProjectUpdate, db: Session = Depends(get_db)):
    db_project = db.query(Project).filter(Project.id == project_id).first()
    if db_project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    if project.title is not None:
        db_project.title = project.title
    if project.type is not None:
        db_project.type = project.type
    if project.year is not None:
        db_project.year = project.year
    if project.image is not None:
        db_project.image = project.image
    if project.description is not None:
        db_project.description = project.description
    if project.team is not None:
        db_project.team = project.team
    if project.supervisors is not None:
        db_project.supervisors = project.supervisors

    db.commit()
    db.refresh(db_project)
    return db_project

@app.post("/change_password")
def change_password(
    user_id: int = Form(...),
    current_password: str = Form(...),
    new_password: str = Form(...)
):
    db: Session = SessionLocal()
    user = db.query(User).filter(User.id == user_id).first()

    if not user:
        db.close()
        raise HTTPException(status_code=404, detail="User not found")

    hashed = user.password_hash
    if isinstance(hashed, bytes):
        hashed_bytes = hashed
    else:
        hashed_bytes = hashed.encode('utf-8')

    if not bcrypt.checkpw(current_password.encode('utf-8'), hashed_bytes):
        db.close()
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    hashed_new_password = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    user.password_hash = hashed_new_password
    db.commit()
    db.close()

    return {"message": "Password updated successfully"}

@app.delete("/projects/{project_id}")
def delete_project(project_id: int, db: Session = Depends(get_db)):
    try:
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Delete associated files from disk and database
        for file_item in project.files:
            if os.path.exists(file_item.path):
                os.remove(file_item.path)
            db.delete(file_item)
        
        # Delete project directory
        project_dir = os.path.join("uploads", str(project_id))
        if os.path.exists(project_dir):
            shutil.rmtree(project_dir)

        db.delete(project)
        db.commit()
        return {"detail": "Project deleted"}
    
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

# ------------------ FILE ROUTES ------------------

@app.get("/index", response_class=HTMLResponse)
def index_page():
    with open("static/index.html", "r", encoding="utf-8") as f:
        html_content = f.read()
    return html_content

@app.get("/files")
def get_files(db: Session = Depends(get_db)):
    files = db.query(FileModel).all()
    return files

@app.put("/files/{file_id}")
def update_file(file_id: int, name: str, path: str, project_id: int, db: Session = Depends(get_db)):
    file = db.query(FileModel).filter(FileModel.id == file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")
    
    file.name = name
    file.path = path
    file.project_id = project_id

    db.commit()
    db.refresh(file)
    return file

@app.delete("/files/{file_id}")
def delete_file(file_id: int, db: Session = Depends(get_db)):
    file = db.query(FileModel).filter(FileModel.id == file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")
    
    if os.path.exists(file.path):
        os.remove(file.path) # Delete the physical file
    
    db.delete(file)
    db.commit()
    return {"detail": "File deleted"}

# ------------------ DOWNLOAD ROUTE ------------------

@app.get("/download_file/{file_id}")
def download_file(file_id: int, db: Session = Depends(get_db)):
    file = db.query(FileModel).filter(FileModel.id == file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found in database")
    
    filepath = file.path
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found on disk")

    return FileResponse(path=filepath, filename=file.name, media_type='application/octet-stream')

# ------------------ PREVIEW ROUTE ------------------

@app.get("/preview_file/{file_id}")
def preview_file(file_id: int, db: Session = Depends(get_db)):
    file = db.query(FileModel).filter(FileModel.id == file_id).first()
    
    if not file:
        raise HTTPException(status_code=404, detail="File not found in database")
    
    filepath = file.path
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found on disk")

    file_extension = os.path.splitext(file.name)[1].lower()
    media_type, _ = mimetypes.guess_type(file.name)
    
    if media_type is None:
        media_type = "application/octet-stream"

    preview_types = {
        '.pdf': 'application/pdf',
        '.png': 'image/png',
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.gif': 'image/gif',
        '.webp': 'image/webp',
        '.svg': 'image/svg+xml',
        '.mp4': 'video/mp4',
        '.webm': 'video/webm',
        '.ogg': 'video/ogg',
        '.txt': 'text/plain',
        '.html': 'text/html',
        '.css': 'text/css',
        '.js': 'text/javascript',
        '.json': 'application/json',
        '.xml': 'application/xml'
    }
    
    if file_extension in preview_types:
        correct_media_type = preview_types[file_extension]
        return FileResponse(
            path=filepath,
            media_type=correct_media_type,
            filename=file.name,
            headers={
                "Content-Disposition": "inline",
                "Cache-Control": "no-cache"
            }
        )
    else:
        return FileResponse(
            path=filepath,
            media_type=media_type,
            filename=file.name,
            headers={
                "Content-Disposition": f"attachment; filename=\"{file.name}\"",
                "Cache-Control": "no-cache"
            }
        )

@app.put("/files/{file_id}/rename")
def rename_file(file_id: int, new_name: str = Form(...), db: Session = Depends(get_db)):
    try:
        file = db.query(FileModel).filter(FileModel.id == file_id).first()
        if not file:
            raise HTTPException(status_code=404, detail="File not found")
        
        old_name = file.name
        old_path = file.path
        
        # Construct new path
        directory = os.path.dirname(old_path)
        new_path = os.path.join(directory, new_name)

        # Rename the physical file
        os.rename(old_path, new_path)

        # Update the file name and path in the database
        file.name = new_name
        file.path = new_path
        
        db.commit()
        db.refresh(file)
        
        return {
            "message": "File renamed successfully",
            "old_name": old_name,
            "new_name": new_name,
            "file": {
                "id": file.id,
                "name": file.name,
                "path": file.path,
                "project_id": file.project_id
            }
        }
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Physical file not found on disk.")
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/upload", response_class=HTMLResponse)
def upload_page():
    with open("static/upload.html", "r", encoding="utf-8") as f:
        html_content = f.read()
    return html_content

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.post("/signin")
async def signin(email: str = Form(...), password: str = Form(...)):
    cursor.execute("SELECT id, name, password_hash FROM users WHERE email = %s", (email,))
    result = cursor.fetchone()
    
    if not result:
        raise HTTPException(status_code=400, detail="User not found")

    user_id, name, hashed_password = result

    if bcrypt.checkpw(password.encode('utf-8'), hashed_password.encode('utf-8')):
        return {
            "message": "Login successful",
            "user_id": user_id,
            "name": name
        }
    else:
        raise HTTPException(status_code=400, detail="Invalid password")

@app.get("/string")
def catch_unused():
    return {"message": "This shouldn't be called."}

app.include_router(router)

class FolderCreateRequest(BaseModel):
    folder_name: str
    parent_folder: Optional[str] = None
    
@app.post("/projects/{project_id}/create_folder")
def create_folder(project_id: int, request: FolderCreateRequest, db: Session = Depends(get_db)):
    try:
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        folder_name = request.folder_name.strip()
        if not folder_name:
            raise HTTPException(status_code=400, detail="Folder name cannot be empty.")

        parent_folder = request.parent_folder.strip() if request.parent_folder else None

        if parent_folder:
            # Ensure parent folder exists and is a folder entry
            parent_db_folder = db.query(FileModel).filter(
                FileModel.project_id == project_id,
                FileModel.folder == parent_folder,
                FileModel.name == None # It's a folder entry
            ).first()
            if not parent_db_folder:
                raise HTTPException(status_code=404, detail=f"Parent folder '{parent_folder}' not found.")
            
            full_folder_path = os.path.join(parent_folder, folder_name).replace("\\", "/")
        else:
            full_folder_path = folder_name

        # Check for existing folder with the same path
        existing_folder = db.query(FileModel).filter(
            FileModel.project_id == project_id,
            FileModel.folder == full_folder_path,
            FileModel.name == None
        ).first()

        if existing_folder:
            raise HTTPException(status_code=400, detail="Folder with this name already exists at this location.")

        # Create physical directory
        project_base_dir = os.path.join("uploads", str(project_id))
        physical_folder_path = os.path.join(project_base_dir, full_folder_path)
        os.makedirs(physical_folder_path, exist_ok=True)

        # Create database entry for the folder
        folder_entry = FileModel(
            name=None, # Name is None for folders
            path=physical_folder_path, # Path points to the physical directory
            project_id=project_id,
            folder=full_folder_path # This is the logical path of the folder itself
        )

        db.add(folder_entry)
        db.commit()
        db.refresh(folder_entry)

        return {
            "id": folder_entry.id,
            "folder_path": full_folder_path,
            "message": "Folder created successfully"
        }

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/projects/{project_id}/folder_structure")
def get_folder_structure(project_id: int, current_folder: Optional[str] = None, db: Session = Depends(get_db)):
    """
    Get the contents (files and direct subfolders) of a specific folder within a project.
    If current_folder is None, returns contents of the root.
    """
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    # Normalize current_folder path
    if current_folder:
        current_folder = current_folder.strip('/')
        if not current_folder: # If it was just '/'
            current_folder = None

    files_in_current_folder = []
    folders_in_current_folder = []

    all_items = db.query(FileModel).filter(FileModel.project_id == project_id).all()

    for item in all_items:
        if item.name is None: # It's a folder entry
            # Check if this folder is a direct child of current_folder
            if current_folder is None: # Looking for root-level folders
                if '/' not in item.folder: # No slashes means it's a direct child of root
                    folders_in_current_folder.append({
                        "id": item.id,
                        "name": item.folder, # For folders, 'name' is the last part of the path
                        "path": item.path,
                        "folder": item.folder, # The full logical path of the folder
                        "is_folder": True
                    })
            else: # Looking for subfolders within current_folder
                # Example: current_folder = "folderA", item.folder = "folderA/subfolderB"
                # Check if item.folder starts with current_folder + '/' and has no further slashes
                if item.folder.startswith(current_folder + '/') and '/' not in item.folder[len(current_folder) + 1:]:
                    folders_in_current_folder.append({
                        "id": item.id,
                        "name": item.folder.split('/')[-1], # Extract just the name
                        "path": item.path,
                        "folder": item.folder,
                        "is_folder": True
                    })
        else: # It's a file entry
            # Check if this file belongs to the current_folder
            file_parent_folder = item.folder.strip('/') if item.folder else None
            if file_parent_folder == current_folder:
                files_in_current_folder.append({
                    "id": item.id,
                    "name": item.name,
                    "path": item.path,
                    "folder": item.folder,
                    "type": item.name.split('.')[-1] if '.' in item.name else 'other',
                    "is_folder": False
                })
    
    return {
        "current_path": current_folder if current_folder else "/",
        "files": files_in_current_folder,
        "folders": folders_in_current_folder
    }

@app.put("/folders/{folder_id}/rename")
def rename_folder(folder_id: int, new_name: str = Form(...), db: Session = Depends(get_db)):
    try:
        folder_entry = db.query(FileModel).filter(
            FileModel.id == folder_id,
            FileModel.name == None # Ensure it's a folder entry
        ).first()

        if not folder_entry:
            raise HTTPException(status_code=404, detail="Folder not found or is not a folder entry.")
        
        old_full_path = folder_entry.folder
        
        # Determine parent path
        parent_path = os.path.dirname(old_full_path).replace("\\", "/")
        if parent_path == ".": # Root level folder
            new_full_path = new_name
        else:
            new_full_path = os.path.join(parent_path, new_name).replace("\\", "/")

        # Check for name conflict at the new path
        existing_item_at_new_path = db.query(FileModel).filter(
            FileModel.project_id == folder_entry.project_id,
            FileModel.folder == new_full_path,
            FileModel.name == None # Check for folder conflict
        ).first()
        if existing_item_at_new_path and existing_item_at_new_path.id != folder_id:
            raise HTTPException(status_code=400, detail="A folder with this name already exists at the target location.")

        # Rename physical directory
        old_physical_path = folder_entry.path
        new_physical_path = os.path.join(os.path.dirname(old_physical_path), new_name)
        os.rename(old_physical_path, new_physical_path)

        # Update the folder entry itself
        folder_entry.folder = new_full_path
        folder_entry.path = new_physical_path
        db.add(folder_entry) # Re-add to session to mark as dirty

        # Update all children (files and subfolders)
        # This is crucial: update the 'folder' field for all items whose 'folder' starts with the old_full_path
        # and update their 'path' field accordingly.
        items_to_update = db.query(FileModel).filter(
            FileModel.project_id == folder_entry.project_id,
            FileModel.folder.like(f"{old_full_path}%")
        ).all()

        for item in items_to_update:
            if item.folder.startswith(old_full_path):
                relative_path_in_old_folder = item.folder[len(old_full_path):].lstrip('/')
                item.folder = os.path.join(new_full_path, relative_path_in_old_folder).replace("\\", "/")
            
            # Update physical path for files and subfolders
            if item.path.startswith(old_physical_path):
                relative_physical_path = item.path[len(old_physical_path):].lstrip(os.sep)
                item.path = os.path.join(new_physical_path, relative_physical_path)
            db.add(item) # Mark as dirty

        db.commit()
        db.refresh(folder_entry) # Refresh the main folder entry

        return {
            "message": "Folder renamed successfully",
            "old_path": old_full_path,
            "new_path": new_full_path,
            "folder": {
                "id": folder_entry.id,
                "name": new_name,
                "folder": folder_entry.folder,
                "path": folder_entry.path
            }
        }
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Physical folder not found on disk.")
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error renaming folder: {str(e)}")

@app.delete("/folders/{folder_id}")
def delete_folder(folder_id: int, db: Session = Depends(get_db)):
    try:
        folder_entry = db.query(FileModel).filter(
            FileModel.id == folder_id,
            FileModel.name == None  # Ensure it's a folder entry
        ).first()
        
        if not folder_entry:
            raise HTTPException(status_code=404, detail="Folder not found or is not a folder entry.")

        folder_full_path = folder_entry.folder
        project_id = folder_entry.project_id

        # Find all files and subfolders within this folder (including the folder itself)
        items_to_delete = db.query(FileModel).filter(
            FileModel.project_id == project_id,
            (FileModel.folder == folder_full_path) | (FileModel.folder.like(f"{folder_full_path}/%"))
        ).all()

        # Delete physical files and directories
        for item in items_to_delete:
            if item.name is not None: # It's a file
                if os.path.exists(item.path):
                    os.remove(item.path)
            # Folders will be deleted by rmtree below

        # Delete database entries
        for item in items_to_delete:
            db.delete(item)

        # Delete the physical folder and its contents
        physical_folder_path = folder_entry.path
        if os.path.exists(physical_folder_path):
            shutil.rmtree(physical_folder_path)

        db.commit()
        return {"message": "Folder and its contents deleted successfully"}

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/projects/{project_id}/upload_file")
def upload_file(
    project_id: int,
    upload: UploadFile = File(...),
    file_name: Optional[str] = Form(None), # Optional custom file name
    folder: Optional[str] = Form(None), # Optional folder path
    db: Session = Depends(get_db)
):
    try:
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        # Determine the target directory for the upload
        project_base_dir = os.path.join("uploads", str(project_id))
        
        target_dir = project_base_dir
        if folder:
            # Ensure the folder path is valid and exists as a folder entry in DB
            db_folder_entry = db.query(FileModel).filter(
                FileModel.project_id == project_id,
                FileModel.folder == folder,
                FileModel.name == None # It's a folder entry
            ).first()
            if not db_folder_entry:
                raise HTTPException(status_code=404, detail=f"Target folder '{folder}' not found in project.")
            target_dir = db_folder_entry.path # Use the physical path from the folder entry

        os.makedirs(target_dir, exist_ok=True)

        # Determine the final file name
        final_file_name = file_name if file_name else upload.filename
        file_path = os.path.join(target_dir, final_file_name)

        # Check for file name conflict
        existing_file = db.query(FileModel).filter(
            FileModel.project_id == project_id,
            FileModel.folder == folder,
            FileModel.name == final_file_name
        ).first()
        if existing_file:
            raise HTTPException(status_code=400, detail=f"File '{final_file_name}' already exists in this folder.")

        # Save the file
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(upload.file, buffer)

        # Create database entry
        new_file = FileModel(
            name=final_file_name,
            path=file_path,
            project_id=project_id,
            folder=folder # Store the logical folder path
        )

        db.add(new_file)
        db.commit()
        db.refresh(new_file)

        return {
            "id": new_file.id,
            "name": new_file.name,
            "path": new_file.path,
            "folder": new_file.folder,
            "message": "File uploaded successfully"
        }

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/signin", response_class=HTMLResponse)
def signin_page():
    signin_html = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>SIGN IN | CAIRO UNIVERSITY ENGINEERING CENTER FOR ARCHEOLOGY AND ENVIRONMENT PROJECTS</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Rubik:wght@300;400;500;600;700&display=swap');
        body {
            font-family: 'Rubik', sans-serif;
            background-color: #f8fafc;
        }
    </style>
</head>
<body class="flex flex-col min-h-screen">
    <header class="bg-gradient-to-r from-blue-600 to-blue-800 text-white shadow-lg">
        <div class="container mx-auto px-4 py-6">
            <h1 class="text-2xl font-bold">Cairo University</h1>
            <p class="text-blue-100">Engineering Center for Archeology and Environment</p>
        </div>
    </header>

    <main class="container mx-auto px-4 py-8 flex-grow">
        <div class="bg-white rounded-lg shadow p-6">
            <h2 class="text-xl font-semibold mb-4 text-gray-700">Sign in</h2>
            <form id="registrationForm" class="space-y-4">
                <input type="email" name="email" placeholder="Email Address" class="w-full border px-3 py-2 rounded" required>
                <div class="relative">
                    <input type="password" id="passwordInput" name="password" placeholder="Password" class="w-full border px-3 py-2 rounded" required>
                    <button type="button" onclick="togglePassword()" class="absolute right-3 top-2 text-gray-600 text-sm">👁️</button>
                </div>
                <div class="flex justify-end">
                    <button type="submit" class="px-4 py-2 bg-blue-600 text-white rounded-md hover:bg-blue-700">Sign in</button>
                </div>
            </form>
        </div>
    </main>

    <footer class="bg-gray-800 text-white py-8 mt-12">
        <div class="container mx-auto px-4 text-center">
            <p>© 2023 ECAE, Cairo University. All rights reserved.</p>
        </div>
    </footer>

<script>
function togglePassword() {
    const input = document.getElementById("passwordInput");
    input.type = input.type === "password" ? "text" : "password";
}

document.getElementById('registrationForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const formData = new FormData(e.target);

    try {
        const response = await fetch('/signin', {
            method: 'POST',
            body: formData
        });

        const result = await response.json();

        if (response.ok && result.message === "Login successful" && result.user_id) {
            localStorage.setItem("user_id", String(result.user_id));
            localStorage.setItem("user_name", String(result.name || ''));
            
            window.location.href = "/index";
        } else {
            alert(result.detail || result.message || "Login failed");
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Something went wrong. Try again.');
    }
});
</script>
</body>
</html>
    """
    return HTMLResponse(content=signin_html)

