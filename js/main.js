document.getElementById('year').textContent=new Date().getFullYear();
if (window.lucide) window.lucide.createIcons();
document.getElementById('menu').addEventListener('click',()=>document.getElementById('links').classList.toggle('open'));
document.querySelectorAll('#links a').forEach(a=>a.addEventListener('click',()=>document.getElementById('links').classList.remove('open')));
document.getElementById('enquiry').addEventListener('submit',e=>{
  e.preventDefault();
  const f=new FormData(e.target);
  const msg=['Admission enquiry — Shehra Public School','Parent: '+f.get('parent'),'Phone: '+f.get('phone'),'Student: '+(f.get('student')||'Not provided'),'Class: '+(f.get('class')||'Not selected'),'Message: '+(f.get('message')||'—')].join('\n');
  window.open('https://wa.me/918228008442?text='+encodeURIComponent(msg),'_blank');
});
