"""Admin controls for updating syFinance."""

import streamlit as st

from utils.app_updates import (
    RELEASES,
    UpdateError,
    check_for_update,
    install_update,
    installed_version,
    is_source_checkout,
)
from utils.auth import require_admin, require_login

require_login()
require_admin()

st.title("App Updates")

if not is_source_checkout():
    st.info("Download an update for this installation from GitHub.")
    st.link_button("View releases", RELEASES)
    st.stop()

st.write(f"Installed version: {installed_version()}")

if st.session_state.get("app_update_installed"):
    st.success(
        f"Installed {st.session_state.app_update_installed}. Stop and restart syFinance."
    )
    st.markdown(
        "With uv, relaunch using `uv run streamlit run main.py`. "
        "With pip, run `python -m pip install -r requirements.txt` before relaunching."
    )
    st.stop()

if st.button("Check for updates"):
    st.session_state.pop("app_update_available", None)
    try:
        with st.spinner("Checking for updates…"):
            st.session_state.app_update_available = check_for_update()
    except UpdateError as exc:
        st.error(str(exc))

if "app_update_available" in st.session_state:
    release = st.session_state.app_update_available
    if release is None:
        st.info("syFinance is up to date.")
    else:
        st.info(f"Version {release.tag} is available.")
        if st.button("Update now", type="primary"):
            try:
                with st.spinner(f"Installing {release.tag}…"):
                    install_update(release)
                st.session_state.app_update_installed = release.tag
                st.session_state.pop("app_update_available", None)
                st.rerun()
            except UpdateError as exc:
                st.error(str(exc))
