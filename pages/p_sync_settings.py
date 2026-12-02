"""Configure and control one encrypted remote snapshot per account."""

import streamlit as st

from utils.auth import require_login
from utils import sync as cloud_sync

require_login()
st.set_page_config(page_title="Data Sync", layout="wide")
st.title("Data Sync")
user_id = int(st.session_state.user_id)
current = cloud_sync.config_for(user_id)
st.caption("Your financial data stays available locally. Unlock sync each login session.")

provider = st.selectbox(
    "Destination", ["github", "smb", "postgres"],
    index=["github", "smb", "postgres"].index(current["provider"]) if current else 0,
)
with st.form("destination"):
    if provider == "github":
        repository = st.text_input("GitHub repository (owner/name)")
        token = st.text_input("GitHub token", type="password")
    elif provider == "smb":
        smb_path = st.text_input("SMB share path (\\\\server\\share\\folder)")
        smb_user = st.text_input("SMB username")
        smb_password = st.text_input("SMB password", type="password")
    else:
        dsn = st.text_input("PostgreSQL connection string", type="password")
        user_key = st.text_input("PostgreSQL snapshot key", value=f"syfinance-user-{user_id}")
    passphrase = st.text_input("Sync passphrase", type="password")
    if st.form_submit_button("Save destination"):
        try:
            if provider == "github":
                settings = {"repository": repository.strip(), "token": token}
            elif provider == "smb":
                settings = {"path": smb_path.strip(), "server": smb_path.strip().split("\\")[2],
                    "username": smb_user, "password": smb_password}
            else:
                settings = {"dsn": dsn, "user_key": user_key.strip()}
            cloud_sync._location(provider, settings)
            cloud_sync.configure(user_id, provider, settings, passphrase)
            st.session_state.sync_passphrase = passphrase
            st.success("Destination saved. Choose Sync now to upload your data.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save destination: {exc}")

if current:
    st.subheader("Current sync")
    st.write(f"Destination: {current['provider']}")
    st.write(f"Status: {'Pending' if current['pending'] else 'Synced'}")
    if current["last_sync"]:
        st.write(f"Last sync: {current['last_sync']}")
    if current["last_error"]:
        st.warning(f"Last sync error: {current['last_error']}")
    unlock = st.text_input("Unlock sync", type="password")
    if unlock:
        st.session_state.sync_passphrase = unlock
    if st.button("Sync now"):
        try:
            result = cloud_sync.sync(user_id, st.session_state.get("sync_passphrase"))
            st.session_state.sync_result = result
            st.info(result.replace("_", " ").capitalize())
        except Exception as exc:
            st.error(f"Sync failed: {exc}")
    if st.checkbox("I understand restore replaces my local financial data"):
        if st.button("Restore from destination"):
            try:
                cloud_sync.sync(user_id, st.session_state.get("sync_passphrase"), "restore")
                st.success("Restored")
            except Exception as exc:
                st.error(f"Restore failed: {exc}")
    if st.session_state.get("sync_result") in ("conflict", "remote_found"):
        st.warning("The remote snapshot differs from local data. Choose which copy to keep.")
        if st.button("Upload local copy"):
            try:
                cloud_sync.sync(user_id, st.session_state.get("sync_passphrase"), "upload")
                st.session_state.sync_result = None
                st.success("Uploaded")
            except Exception as exc:
                st.error(str(exc))
        if st.button("Restore remote copy"):
            try:
                cloud_sync.sync(user_id, st.session_state.get("sync_passphrase"), "restore")
                st.session_state.sync_result = None
                st.success("Restored")
            except Exception as exc:
                st.error(str(exc))
