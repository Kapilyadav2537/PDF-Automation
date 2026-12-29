#!/usr/bin/env python3
"""
A script to upload files to Google Drive using the Google Drive API v3.
Based on Google Developer Knowledge.
"""

import argparse
import os
import mimetypes
import pickle
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
import google.auth
from google.oauth2 import service_account
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

# If modifying these scopes, delete the token file.
SCOPES = ['https://www.googleapis.com/auth/drive.file']

def authenticate(service_account_path=None, credentials_path=None, token_path='token.pickle'):
    """
    Authenticate using one of the following methods in order of priority:
    1. Service Account key file (if service_account_path is provided)
    2. OAuth 2.0 Installed client flow (if credentials_path is provided)
    3. Google Application Default Credentials (ADC) (default fallback)
    """
    if service_account_path:
        print(f"Authenticating using Service Account: {service_account_path}")
        return service_account.Credentials.from_service_account_file(
            service_account_path, scopes=SCOPES
        )

    if credentials_path:
        print(f"Authenticating using OAuth credentials: {credentials_path}")
        creds = None
        # The file token.pickle stores the user's access and refresh tokens, and is
        # created automatically when the authorization flow completes for the first time.
        if os.path.exists(token_path):
            with open(token_path, 'rb') as token:
                creds = pickle.load(token)
        # If there are no (valid) credentials available, let the user log in.
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    credentials_path, SCOPES
                )
                creds = flow.run_local_server(port=0)
            # Save the credentials for the next run
            with open(token_path, 'wb') as token:
                pickle.dump(creds, token)
        return creds

    print("Authenticating using Application Default Credentials (ADC)")
    creds, _ = google.auth.default(scopes=SCOPES)
    return creds

def upload_file(file_path, name=None, folder_id=None, mime_type=None, creds=None):
    """
    Uploads a file to Google Drive.
    """
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Local file not found: {file_path}")

    # Use filename if name is not specified
    if not name:
        name = os.path.basename(file_path)

    # Guess mime type if not specified
    if not mime_type:
        mime_type, _ = mimetypes.guess_type(file_path)
        if not mime_type:
            mime_type = 'application/octet-stream'
        print(f"Guessed MIME type: {mime_type}")

    try:
        # Create Google Drive API client
        service = build('drive', 'v3', credentials=creds)

        # File metadata
        file_metadata = {'name': name}
        if folder_id:
            file_metadata['parents'] = [folder_id]

        # Media upload source
        media = MediaFileUpload(file_path, mimetype=mime_type, resumable=True)

        print(f"Uploading '{name}' ({mime_type}) to Google Drive...")
        
        # Call the drive API files.create method
        file = service.files().create(
            body=file_metadata,
            media_body=media,
            fields='id, name, webViewLink'
        ).execute()

        print(f"Upload successful!")
        print(f"File ID: {file.get('id')}")
        print(f"File Name: {file.get('name')}")
        print(f"Web View Link: {file.get('webViewLink')}")
        return file

    except HttpError as error:
        print(f"An API error occurred: {error}")
        return None
    except Exception as error:
        print(f"An unexpected error occurred: {error}")
        return None

def main():
    parser = argparse.ArgumentParser(description="Upload a file to Google Drive")
    parser.add_argument("file_path", help="Path to the local file to upload")
    parser.add_argument("--name", help="Name to give the file in Google Drive (default: same as local filename)")
    parser.add_argument("--folder-id", help="ID of the Google Drive folder to upload into")
    parser.add_argument("--mime-type", help="MIME type of the file (guesses if not specified)")
    
    # Auth arguments
    parser.add_argument("--service-account", help="Path to Google Service Account JSON key file")
    parser.add_argument("--credentials", help="Path to client_secrets.json OAuth credentials file")
    parser.add_argument("--token-pickle", default="token.pickle", help="Path to save/load OAuth tokens (default: token.pickle)")

    args = parser.parse_args()

    try:
        creds = authenticate(
            service_account_path=args.service_account,
            credentials_path=args.credentials,
            token_path=args.token_pickle
        )
        upload_file(
            file_path=args.file_path,
            name=args.name,
            folder_id=args.folder_id,
            mime_type=args.mime_type,
            creds=creds
        )
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    main()
