from datetime import date
import streamlit as st

from models.wishlist import Wishlist
from utils import config


from utils.auth import require_login

require_login()

st.set_page_config(page_title=config.APP_NAME, layout="wide")

st.title("Target")
st.markdown("List down your target, goal, or wishlist.")
st.divider()

with st.form("add_wishlist", clear_on_submit=True):
    item_name = st.text_input("Item Name")
    amount = st.number_input(f"Amount ({config.CURRENCY})", min_value=0.0, step=0.10)
    source = st.text_input("Source")
    description = st.text_area("Description")
    priority = st.radio(
        "Priority",
        Wishlist.Priority.CHOICES,
        index=Wishlist.Priority.CHOICES.index(Wishlist.Priority.MEDIUM),
        horizontal=True,
    )
    submitted = st.form_submit_button("Add Item")

if submitted and not item_name.strip():
    st.warning("Item name cannot be empty.")
elif submitted and amount <= 0:
    st.warning("Amount must be greater than zero.")
elif submitted and not description.strip():
    st.warning("Please add a description.")
elif submitted:
    date_submitted = date.today()
    new_data = {
        "dateCreated": str(date_submitted),
        "name": item_name.strip(),
        "amount": float(amount),
        "source": str(source),
        "description": str(description),
        "status": "NOT COMPLETE",
        "priority": priority,
        "user": int(st.session_state.user_id),
    }
    new_wishlist = Wishlist.new(**new_data)
    new_wishlist.save()

st.divider()
st.subheader("Wishlist")


def truncate_text(text, length=50):
    text = text or ""
    if len(text) > length:
        return text[:length] + "..."
    return text


def update_priority(item_id, widget_key):
    user_id = int(st.session_state.user_id)
    item = Wishlist.objects().filter(id=item_id, user_id=user_id).first()
    if item is None:
        st.warning("This item is no longer available.")
        return
    item.priority = st.session_state[widget_key]
    item.save()


@st.fragment
def wishlist_listing_section():
    user_id = int(st.session_state.user_id)
    wishlist = (
        Wishlist.objects()
        .filter(user_id=user_id)
        .all(order_by="id", order="desc")
    )
    if not wishlist:
        st.session_state.wishlist_page = 1
        st.info("No items in your wishlist yet.")
        return

    items_by_id = {wish.id: wish for wish in wishlist}

    page_size = 5
    total_items = len(wishlist)
    total_pages = (total_items - 1) // page_size + 1

    st.session_state.wishlist_page = min(
        max(1, st.session_state.get("wishlist_page", 1)), total_pages
    )

    col1, col2, col3 = st.columns([2, 1, 2])
    with col1:
        if st.button("Previous") and st.session_state.wishlist_page > 1:
            st.session_state.wishlist_page -= 1
    with col3:
        if st.button("Next") and st.session_state.wishlist_page < total_pages:
            st.session_state.wishlist_page += 1
    with col2:
        st.html(
            f"<p style='text-align: center;'>{st.session_state.wishlist_page} of {total_pages}</p>"
        )

    start_idx = (st.session_state.wishlist_page - 1) * page_size
    end_idx = start_idx + page_size
    st.write("### Wishlist Items")
    for item in wishlist[start_idx:end_idx]:
        row = item.to_dict()
        with st.container(border=True):
            st.markdown(f"**Name:** {row['name']}")
            st.markdown(f"**Date Created:** {row['dateCreated']}")
            st.markdown(f"**Amount:** {config.fmt(row['amount'])}")

            truncated_source = truncate_text(row["source"])
            with st.expander("Source (click to expand)"):
                st.write(row["source"])
            st.write(f"Preview: {truncated_source}")

            truncated_description = truncate_text(row["description"])
            with st.expander("Description (click to expand)"):
                st.write(row["description"])
            st.write(f"Preview: {truncated_description}")

            st.markdown(f"**Status:** {row['status']}")
            priority_key = f"wishlist_priority_{item.id}"
            st.radio(
                "Priority",
                Wishlist.Priority.CHOICES,
                index=Wishlist.Priority.CHOICES.index(item.priority),
                key=priority_key,
                horizontal=True,
                help="Changes are saved immediately.",
                on_change=update_priority,
                args=(item.id, priority_key),
            )

    st.markdown("---")
    # -----------------------------
    # Update Item Status
    # -----------------------------
    st.markdown("### Update Item Status")
    selected_id = st.selectbox(
        "Select Item",
        list(items_by_id),
        format_func=lambda item_id: f"{items_by_id[item_id].name} (#{item_id})",
    )
    _status = [
        Wishlist.Status.NOT_COMPLETE,
        Wishlist.Status.COMPLETED,
        Wishlist.Status.CANCELED,
        Wishlist.Status.ON_HOLD,
    ]
    new_status = st.selectbox("New Status", _status)

    if st.button("Update Status"):
        item = Wishlist.objects().filter(id=selected_id, user_id=user_id).first()
        if item:
            item.status = new_status
            item.save()
            st.toast(f"Status of '{item.name}' updated to {new_status}.")
            st.rerun()
        else:
            st.warning("This item is no longer available.")

    if st.button("Delete"):
        delete_item_dialog(user_id, selected_id, items_by_id[selected_id].name)


@st.dialog("Confirm delete")
def delete_item_dialog(user_id, item_id, name):
    st.warning(f"Are you sure you want to delete **{name}**?")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Cancel"):
            st.rerun()
    with col2:
        if st.button("Delete", type="primary", key="confirm_wishlist_delete"):
            item = Wishlist.objects().filter(id=item_id, user_id=user_id).first()
            if item:
                item.delete()
                item.save()
                st.toast("Deleted.")
            else:
                st.toast("This item is no longer available.")
            st.rerun()


wishlist_listing_section()
