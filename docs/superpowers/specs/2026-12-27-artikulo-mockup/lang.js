const nodes=[...document.querySelectorAll("[data-en]")];nodes.forEach(n=>n.dataset.fil=n.textContent);
const set=l=>{nodes.forEach(n=>n.textContent=n.dataset[l]);document.documentElement.lang=l;
document.querySelectorAll("[data-lang]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.lang===l));try{localStorage.lang=l}catch{}};
document.querySelectorAll("[data-lang]").forEach(b=>b.addEventListener("click",()=>set(b.dataset.lang)));
try{if(localStorage.lang==="en")set("en")}catch{}
