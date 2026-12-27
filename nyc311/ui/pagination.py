"""Direct page selection shared by the two independently paginated tables."""
import streamlit as st
from nyc311.data import api


def select(key, number=1):
    st.session_state[key] = number
    st.session_state.pop(key+"_error", None)
    st.session_state[key+"_target"] = ""


def jump(key, pages):
    # Keep the original input until validation so a decimal is never rounded.
    raw = st.session_state.get(key+"_target", "").strip()
    digits = raw.lstrip("0")
    if (raw.isascii() and raw.isdecimal() and digits and
            len(digits) <= len(str(pages)) and int(digits) <= pages):
        select(key, int(digits))
    else:
        st.session_state[key+"_error"] = f"Enter a whole page number from 1 to {pages:,}."


def render(key, number, total, size):
    pages = (total+api.PAGE_SIZE-1)//api.PAGE_SIZE
    offset = (number-1)*api.PAGE_SIZE
    prefix = "case" if key == "case_page" else "explore"
    with st.container(key=prefix+"_pagination", horizontal=True, vertical_alignment="center", gap="small"):
        st.html(f'<div class="range">{offset+1 if size else 0:,}–{offset+size:,} of {total:,} records</div>')
        st.button("",key=prefix+"_prev",icon=":material/chevron_left:",help="Previous page",
                  disabled=number<=1,on_click=select,args=(key,number-1))
        st.html(f'<div class="range">Page {number:,} of {pages:,}</div>',width="content")
        st.button("",key=prefix+"_next",icon=":material/chevron_right:",help="Next page",
                  disabled=number>=pages,on_click=select,args=(key,number+1))
        if pages > 1:
            with st.form(prefix+"_jump", border=False, width=184):
                with st.container(horizontal=True,vertical_alignment="center",gap="small"):
                    st.text_input("Go to page",key=key+"_target",placeholder="Go to page",
                                  label_visibility="collapsed",width=115,autocomplete="off")
                    st.form_submit_button("Go",key=prefix+"_go",on_click=jump,args=(key,pages))
    if pages>1 and st.session_state.get(key+"_error"):
        st.warning(st.session_state[key+"_error"])
