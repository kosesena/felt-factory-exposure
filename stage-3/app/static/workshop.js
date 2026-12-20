(function(){
"use strict";

// All coordinates refer to the original 1672 × 941 workshop. The grip,
// conveyor and contact shadows advance on the same six-second clock.
const canvas=document.getElementById("line");
const c=canvas.getContext("2d");
const factory=document.getElementById("factory");
const stations=[
  ["Core","Weld",211,392], ["Product","Polish",502,392],
  ["Audit","Seal",811,369], ["Verify","Check",1181,395], ["Lead","Launch",1384,244]
];
for (const [name,action,x,y] of stations) {
  const label=document.createElement("span");
  label.textContent=name;
  label.className="pin";
  label.style.left=x/16.72+"%";
  label.style.top=y/9.41+"%";
  document.getElementById("stations").append(label);
  const step=document.createElement("li");
  step.textContent=name;
  const detail=document.createElement("small");
  detail.textContent=action;
  step.append(detail);
  document.getElementById("steps").append(step);
}

const tau=Math.PI*2;
const clamp=t=>Math.min(1,Math.max(0,t));
const mix=(a,b,u)=>a+(b-a)*u;
function ease(t,a,b) {
  const u=clamp((t-a)/(b-a));
  return u*u*(3-2*u);
}
function pulse(t,a,b,d,e) {
  return ease(t,a,b)-ease(t,d,e);
}
function pose(x,y,angle,draw) {
  c.save();
  c.translate(x,y);
  c.rotate(angle);
  draw();
  c.restore();
}
function fill(path,color) {
  c.fillStyle=color;
  c.fill(new Path2D(path));
}
function line(path,color,width,dash=[]) {
  c.save();
  c.strokeStyle=color;
  c.lineWidth=width;
  c.setLineDash(dash);
  c.lineJoin=c.lineCap="round";
  c.stroke(new Path2D(path));
  c.restore();
}
function oval(x,y,w,h,color) {
  c.beginPath();
  c.ellipse(x,y,w,h,0,0,tau);
  c.fillStyle=color;
  c.fill();
}
function light(x,y,r,tint,strength) {
  if (strength<=0) return;
  const glow=c.createRadialGradient(x,y,0,x,y,r);
  glow.addColorStop(0,"#fffbe6");
  glow.addColorStop(.26,tint);
  glow.addColorStop(1,"transparent");
  c.save();
  c.globalAlpha*=strength;
  c.globalCompositeOperation="lighter";
  oval(x,y,r,r,glow);
  c.restore();
}
let room,workers,felt,background;
function cut(path) {
  c.save();
  c.clip(new Path2D(path));
  c.drawImage(workers,0,0);
  c.restore();
}

const parts={};
const partNames=[
  "product-body","verify-body","lead-glove",
  ...["product","audit","verify","lead"].flatMap(name=>[name+"-upper",name+"-forearm"])
];

// Map the centre line of a transparent sleeve to the two joints. The
// rounded end overlaps the pivot and the cuff extends into the glove.
// Padding is measured on the original PNGs, in fractions of the image.
function segment(image,x,y,tx,ty,width,upper) {
  const dx=tx-x, dy=ty-y;
  const length=Math.hypot(dx,dy);
  const top=upper ? .14 : .075;
  const bottom=upper ? .93 : .94;
  const overlap=width*.48;
  const h=(length+overlap+width*.22)/(bottom-top);
  const w=width/(upper ? .70 : .66);
  pose(x,y,Math.atan2(dy,dx)-Math.PI/2,()=>{
    c.drawImage(image,-w/2,-overlap-top*h,w,h);
  });
}
function sleeve(name,x,y,ex,ey,hx,hy,width) {
  segment(parts[name+"-upper"],x,y,ex,ey,width,true);
  segment(parts[name+"-forearm"],ex,ey,hx,hy,width*.96,false);
}
function base() {
  c.imageSmoothingQuality="high";
  c.drawImage(room,0,0);

  // Continue Core's own dark apron underneath the isolated torch.
  pose(25,78,0,()=>{
    c.scale(.9,.9);
    c.save();
    c.clip(new Path2D("M77 740 L135 674 308 680 336 782 323 810 97 810Z"));
    for(let y=669;y<810;y+=20) {
      for(let x=72;x<340;x+=54) c.drawImage(workers,165,665,54,20,x,y,54,20);
    }
    c.restore();
    cut("M45 751 Q-3 718 41 646 L70 613 94 573 124 548 89 563 Q126 392 253 426 Q315 440 314 534 L300 531 335 610 Q426 706 321 794 Q282 783 268 754 L287 709 244 696 220 700 194 688 171 682 160 704 Q190 746 152 774 L125 783 95 760 Z");
    cut("M137 724 L159 699 169 701 Q180 681 202 695 L222 715 235 749 225 741 201 718 Q188 700 170 718 L154 735Z");
  });

  // The complete torso always remains behind the articulated arms.
  // Use the stitched waist strap and brass fasteners from the wide shot.
  c.drawImage(parts["product-body"],359,333,282,514);
  for(let x=438;x<560;x+=12) c.drawImage(workers,474,759,13,12,x,750,12,16);
  for(const x of [437,546]) c.drawImage(workers,454,752,19,19,x,748,19,19);

  // Fill beneath Audit's vest from the unobstructed left hem. The
  // illustration's baked-in conveyor star is excluded from the cut.
  pose(8,0,0,()=>{
    c.drawImage(workers,711,769,53,34,719,768,166,37);
    cut("M689 795 Q641 735 632 701 Q615 652 673 629 Q663 484 766 453 Q805 367 847 453 Q923 474 921 611 L930 749 Q929 796 885 802 L882 788 847 778 829 761 807 779 770 788 764 798Z");
  });

  // The chevron, face and stitched blue body are one uncut image.
  // The lens, handle and right glove come from the same original grip.
  c.drawImage(parts["verify-body"],1042,342,288,493);
  pose(17,5,0,()=>{
    cut("M1156 567 C1156 504 1251 508 1257 570 Q1279 582 1259 595 L1250 604 1271 644 Q1317 631 1324 680 Q1325 724 1283 714 L1250 685 1257 653 1237 610 C1204 634 1154 606 1156 567Z");
  });

  // Only star-free strips of the original belt are used.
  c.drawImage(workers,0,842,1672,99,0,842,1672,99);
  for(let x=0;x<1672;x+=64) c.drawImage(workers,505,805,64,38,x,805,64,38);
  background=document.createElement("canvas");
  background.width=canvas.width;
  background.height=canvas.height;
  background.getContext("2d").drawImage(canvas,0,0);
}

function shadow(x,height) {
  const opacity=.75*clamp(1-height/115);
  if (!opacity) return;
  c.save();
  c.globalAlpha=opacity;
  c.shadowBlur=9;
  c.shadowColor="#180617";
  oval(x,827,54,9,"#190817");
  c.restore();
}
function workpiece(x,y,kind,lift=0,angle=0,scale=1) {
  pose(x,y,angle,()=>{
    c.scale(scale,scale);
    const h=mix(84,114,lift);
    light(0,0,94,"#ff9900",.28);
    c.drawImage(felt,-60,-h/2,120,h);
    if (kind===0) line("M-17 -22 L-9 -10 -13 -3 5 10 3 21","#9b4e1b",3,[5,4]);
    if (kind===2) {
      oval(0,-4,17,14,"#ffdf83");
      oval(0,-4,14,11,"#83367c");
      fill("M0 -13 L3 -7 10 -6 5 -2 6 4 0 1 -6 4 -5 -2 -10 -6 -3 -7Z","#ffdf83");
    }
    if (kind===3) {
      oval(0,-3,20,17,"#ffeb94");
      oval(0,-3,17,14,"#176646");
      line("M-9 -3 L-3 3 10 -10","#eaffbf",5);
    }
  });
}
function welding(t) {
  const down=pulse(t,.02,.29,1,1.27);
  const power=pulse(t,.29,.34,.94,1.01);
  if (down>0) {
    c.save();
    c.globalAlpha=down;
    pose(222,484+down*109,0,()=>{
      const visor="M-94 -34 Q0 -66 91 -36 L83 23 Q0 53 -86 28Z";
      fill(visor,"#00353dce");
      line(visor,"#1ca7a4",8);
      line("M-77 -29 Q-12 -49 73 -29","#adffff",3);
      if (power>0) {
        c.globalAlpha*=power;
        light(13+7*Math.sin(t*24),7,32,"#ffb834",1);
        light(13+7*Math.sin(t*24),7,8,"#ffffff",1);
        for(let i=0;i<6;i++){
          const a=i*tau/6+t*4;
          line(`M${13+Math.cos(a)*6} ${7+Math.sin(a)*6} l${Math.cos(a)*10} ${Math.sin(a)*10}`,"#ffcf74",1.5);
        }
      }
    });
    c.restore();
  }
  if(!power) return;
  c.save();
  c.globalAlpha=power;
  light(246,758,73,"#ff911a",.83+.15*Math.sin(t*75));
  for(let i=0;i<21;i++) {
    const a=i*2.4;
    const distance=((t*3+i*.137)%1)*64;
    const x=246+Math.cos(a)*distance, y=758+Math.sin(a)*distance-distance*.53;
    line(`M${x} ${y} l${Math.cos(a)*11} ${Math.sin(a)*11}`,i%2?"#fff9d2":"#ffa637",2.5);
  }
  c.restore();
}
function polish(t,x) {
  const grip=pulse(t,1.04,1.26,2.22,2.4);
  const lift=pulse(t,1.28,1.51,2.01,2.21);
  const wipe=(1-Math.cos(clamp((t-1.51)/.5)*Math.PI*4))/2;
  const y=789-119*lift;
  const left=mix(471,533,grip)+36*wipe;
  const right=mix(580,605,grip);
  const ly=mix(707,y+1,grip)-13*wipe;
  const ry=mix(687,y+12,grip);
  shadow(x,789-y);
  sleeve("product",451,662,417+20*grip,738,left-26,ly+13,32);
  sleeve("product",549,662,555,741,right+6,ry+17,32);
  workpiece(x,y,1,lift);
  pose(left,ly,0,()=>{
    c.scale(.68,.72);
    c.translate(-506,-684);
    cut("M483 708 L522 655 Q546 642 548 680 L558 732 509 750 479 745Z");
  });
  pose(left-506,ly-684,0,()=>cut("M464 703 Q489 651 517 661 Q530 661 523 670 Q535 674 521 681 Q533 688 512 694 Q491 691 483 711Z"));
  pose(right-592,ry-695,0,()=>cut("M589 728 Q585 712 570 698 Q566 688 579 692 Q573 680 587 682 Q579 666 592 669 Q621 684 604 718Z"));
}
function seal(t) {
  const press=pulse(t,2.28,2.64,2.8,3.06);
  const x=mix(974,886,press), y=mix(591,783,press);
  sleeve("audit",918,628,956,674,x+12,y-44,43);
  pose(x,y,.12*(1-press),()=>{
    c.scale(.84,.84);
    c.translate(-967,-600);
    cut("M942 572 Q925 526 958 528 Q955 498 980 498 Q1010 501 1003 532 Q1027 549 1000 591 Q1012 626 969 632 Q914 625 942 572Z");
  });
  if(press>.97) light(x,y,48,"#ffac49",.32);
}
function check(t) {
  const inspect=pulse(t,2.94,3.12,3.33,3.52);
  light(1224,562,47,"#90deff",.48*inspect);
  const press=pulse(t,3.34,3.59,3.77,4.02);
  const x=mix(1132,1206,press), y=mix(722,784,press);
  // Fixed shoulder. The isolated glove moves with the stamp.
  const angle=1.92-.84*press;
  sleeve("verify",1082,641,1082+72*Math.cos(angle),641+72*Math.sin(angle),x-52,y-37,47);
  pose(x,y,.31*press,()=>{
    c.scale(.9,.9);
    c.translate(-1107,-734);
    cut("M1026 715 Q1013 657 1055 657 Q1046 621 1078 621 Q1103 621 1097 659 L1107 688 Q1150 680 1151 716 Q1140 751 1078 755 L1065 725Z");
  });
}

function launch(t) {
  const reach=pulse(t,3.93,4.28,4.48,4.96);
  const swing=clamp((t-4.44)/.53);
  const retract=ease(t,5,5.67);
  const grasp=pulse(t,4.28,4.43,4.91,4.98);
  const lean=reach*.095;
  pose(1408,805,lean,()=>{
    c.scale(1.16,1.16);
    c.translate(-1421,-600);
    cut("M1381 598 L1393 558 1396 480 1384 426 1381 413 Q1314 411 1357 358 L1376 337 1351 247 Q1274 267 1319 207 Q1314 170 1374 151 L1395 154 Q1422 128 1429 173 Q1469 191 1421 211 L1444 328 1453 392 1465 438 1472 480 1471 562 1500 581 1505 598 1458 599 1448 495 1429 495 1427 599Z");
    cut("M1425 391 L1459 388 1483 314 1509 318 1518 307 1530 319 1559 325 1535 447 1448 421 1426 421Z");
  });
  // The palm arrives first. The workpiece stays on the belt through
  // finger closure. Use the same joint for its centre during the lift.
  const approached=ease(t,3.93,4.28);
  const rise=swing*swing*(2-swing);
  const hx=mix(mix(1530,1526,approached)+62*Math.sin(rise*1.97),1530,retract);
  const hy=mix(mix(603,789,approached)-418*rise,603,retract);
  const ex=mix(1460+25*reach+164*ease(rise,0,.6)-44*ease(rise,.7,1),1460,retract);
  const ey=mix(659-14*reach-139*rise,659,retract);
  sleeve("lead",1431+reach*28,502,ex,ey,hx-18,hy+22,36);
  if(t<4.97){
    const x=t<4.44?1526:hx, y=t<4.44?789:hy;
    shadow(x,789-y);
    workpiece(x,y,3,rise,-.2*rise);
  } else if(t<5.48) {
    const u=(t-4.97)/.51;
    const fx=1583-46*u-20*u*u, fy=371-402*u+119*u*u;
    workpiece(fx,fy,3,1,-.2+u*2,1-ease(u,.64,1));
    light(1517,88,130,"#69c8ff",pulse(u,.5,.9,.91,1));
  }
  // Rotate the original gloved fingers over the workpiece, pivoting
  // at the cuff. Opening the grip exposes the star before free flight.
  pose(hx-18,hy+25,-.12-.72*grasp-.13*rise,()=>{
    c.drawImage(parts["lead-glove"],-10,-28,58,58);
  });
}
function frame(t) {
  c.drawImage(background,0,0);
  const shift=320*ease(t,5.35,6);
  for(let x=-64+shift%64;x<1672;x+=64) line(`M${x} 810 h24`,"#82f4ff",3);
  // Stand Lead behind the moving belt. The incoming checked star must
  // pass in front of the boots during the last part of each cycle.
  launch(t);
  if(shift>0) {
    shadow(-74+shift,0);
    workpiece(-74+shift,789,0);
  }
  for(const x of [246,886,1206]) shadow(x+shift,0);
  workpiece(246+shift,789,t<.96?0:1);
  welding(t);
  polish(t,566+shift);
  workpiece(886+shift,789,t<2.76?1:2);
  seal(t);
  workpiece(1206+shift,789,t<3.69?2:3);
  check(t);
}
let last=null, elapsed=0, animation;
function tick(now) {
  if(last!==null) elapsed=(elapsed+(now-last)/1000)%6;
  last=now;
  frame(elapsed);
  animation=requestAnimationFrame(tick);
}
function update() {
  cancelAnimationFrame(animation);
  last=null;
  if(!background || document.hidden || factory.hidden) return;
  frame(elapsed);
  if(!document.body.classList.contains("paused")) animation=requestAnimationFrame(tick);
}
window.addEventListener("motionchange",update);
document.addEventListener("visibilitychange",update);
async function load(name) {
  const image=new Image();
  image.src="/dashboard/assets/art/"+name+".png";
  await image.decode();
  return image;
}
const sources=["workshop","workshop-five","felt-star-hd",...partNames.map(name=>"parts/"+name)];
Promise.all(sources.map(load)).then(images=>{
  [room,workers,felt]=images;
  partNames.forEach((name,i)=>{parts[name]=images[3+i];});
  base();
  update();
}).catch(()=>{document.getElementById("artError").hidden=false;});
})();
