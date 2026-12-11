// Render both panels from the same audited particle. Display rounding never feeds a calculation.
const mentorLabels = {
  PASS:"Đạt", FAIL:"Không đạt", NOT_VERIFIED:"Chưa xác minh",
  ANGULAR_MISS:"Tia LiDAR không đi qua phạm vi giao cắt của hạt.",
  NOT_DETECTED:"Mô phỏng không ghi điểm trả về gắn với Rain ID này.",
  OUT_OF_FRAME:"Vị trí chiếu nằm ngoài khung hoặc sau camera.",
  UNKNOWN_VISIBILITY:"Chưa đủ dữ liệu độ sâu cảnh thật để xác nhận che khuất.",
  OCCLUDED:"Dữ liệu độ sâu cho thấy có lớp gần hơn che hạt.",
  PROTECTED_OBJECT_RAY:"Tia đã có điểm của vật thể chèn và được giữ nguyên.",
  LASER_NUMBER_TO_SENSOR_MAPPING_NOT_AUTHORITATIVELY_VERIFIED:"Chưa xác minh tia thuộc đầu LiDAR trên hay dưới.",
};

function mentorNode(tag,text,className,title) {
  const node=document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(className) node.className=className;
  if(title) node.title=title;
  return node;
}

function mentorCell(text,tone="",key="") {
  return {text,tone,key};
}

function mentorTable(caption,headers,rows) {
  const wrap=mentorNode("div",null,"rain-table-wrap");
  const table=mentorNode("table",null,"rain-table");
  table.append(mentorNode("caption",caption));
  const tr=mentorNode("tr");
  for(const [label,tip] of headers) {
    const th=mentorNode("th",label,"",tip);
    th.scope="col";
    tr.append(th);
  }
  const head=mentorNode("thead"), body=mentorNode("tbody");
  head.append(tr);
  for(const [label,tip,...values] of rows) {
    const line=mentorNode("tr");
    const th=mentorNode("th",label,"",tip);
    th.scope="row";
    line.append(th);
    for(const value of values) {
      const datum=typeof value==="object" ? value : mentorCell(value);
      const cell=mentorNode("td",datum.text,datum.tone ? "rain-tone-"+datum.tone.toLowerCase() : "");
      if(datum.key) cell.dataset.rainValue=datum.key;
      line.append(cell);
    }
    body.append(line);
  }
  table.append(head,body);
  wrap.append(table);
  return wrap;
}

function mentorDetails(title) {
  const details=mentorNode("details",null,"rain-advanced");
  details.append(mentorNode("summary",title));
  return details;
}

const mentorNum=(value,digits=6)=>Number.isFinite(value) ?
  Number(value.toPrecision(digits)).toString() : "Chưa có dữ liệu";
const mentorUnit=(value,unit,digits)=>Number.isFinite(value) ?
  mentorNum(value,digits)+" "+unit : "Chưa có dữ liệu";
const mentorVec=(values,digits)=>values?.map(v=>mentorNum(v,digits)).join("; ") ?? "Chưa có dữ liệu";
const mentorSigned=(value,digits)=>Number.isFinite(value) ?
  (value>0 ? "+" : "")+mentorNum(value,digits) : "Chưa có dữ liệu";
const mentorStatus=code=>mentorCell((mentorLabels[code] || code)+" ("+code+")",code);

function mentorMeasurements(row,audit) {
  const dt=row.camera_ns && row.lidar_ns
    ? Number(BigInt(row.camera_ns)-BigInt(row.lidar_ns))/1e9
    : (row.camera_us-row.lidar_us)/1e6;
  const propagated=row.world_lidar_xyz.map((x,i)=>x+row.velocity[i]*dt);
  const motion=row.world_camera_xyz.map((x,i)=>x-row.world_lidar_xyz[i]);
  const worldError=row.world_camera_xyz.map((x,i)=>x-propagated[i]);
  const [u,v]=row.expected_uv || [];
  const [uRgb,vRgb]=row.observed_uv || [];
  const hasUv=[u,v,uRgb,vRgb].every(Number.isFinite);
  const uvError=hasUv ? [Math.abs(u-uRgb),Math.abs(v-vRgb)] : [null,null];
  const pixelError=hasUv ? Math.hypot(...uvError) : null;
  const depthError=[row.expected_depth_at_observed_m,row.observed_depth_m].every(Number.isFinite) ?
    Math.abs(row.observed_depth_m-row.expected_depth_at_observed_m) : null;
  const motionError=Math.hypot(...worldError);
  // Precision of this arithmetic comparison only. The existing audit gates are unchanged.
  const motionRoundoff=1e-9;
  const field=audit.binding_status!=="PASS" ? "NOT_VERIFIED" :
    motionError<=motionRoundoff && !audit.calibration?.timestamp_adjustment_us ? "PASS" : "FAIL";
  const camera=audit.camera_status==="FAIL" || row.status==="FAIL" ? "FAIL" :
    hasUv && row.anchor_observed && pixelError<=audit.limits.anchor_px &&
    row.trajectory_max_px<=audit.limits.trajectory_px ? "PASS" : "NOT_VERIFIED";
  const rainId=row.observed_rain_id==null ? "NOT_VERIFIED" :
    row.observed_rain_id===row.id && row.id_agrees && audit.binding_status==="PASS" ? "PASS" : "FAIL";
  const depth=depthError==null || !Number.isFinite(row.depth_max_m) ? "NOT_VERIFIED" :
    depthError<=audit.limits.depth_m && row.depth_max_m<=audit.limits.depth_m ? "PASS" : "FAIL";
  const lidar=row.lidar_status==="NOT_DETECTED" ? "NOT_VERIFIED" : row.lidar_status;
  return {dt,propagated,motion,worldError,motionError,motionRoundoff,uvError,pixelError,depthError,
    field,camera,rainId,depth,lidar,cross:row.cross_sensor,visibility:row.status};
}

function renderRainMentor(container,row,audit,selection,comparisonOnly=false) {
  container.replaceChildren();
  if(!row || !audit?.calibration || !audit.limits || !selection) return;
  const m=mentorMeasurements(row,audit);
  const limits=audit.limits;
  const checks=[
    ["Trường mưa và thời điểm","Cùng định danh trường và cùng phương trình chuyển động theo thời điểm cảm biến.",m.field,
      "Cùng field theo binding. Sai lệch số học "+mentorUnit(m.motionError,"m",9)+"."],
    ["Chiếu lên camera","So vị trí dự kiến với neo đo từ buffer RGB và giới hạn quỹ đạo của audit.",m.camera,
      row.observed_uv ? "Có pixel quan sát cho hạt được chọn." : (mentorLabels[row.status] || "Chưa có pixel RGB.")],
    ["Rain ID trong ảnh","Đọc ID tại pixel RGB đã quan sát và kiểm tra binding.",m.rainId,
      row.observed_rain_id==null ? "Chưa có pixel để đọc ID." : "Buffer ghi Rain ID "+row.observed_rain_id+"."],
    ["Độ sâu ảnh","So độ sâu tại cùng pixel dọc vệt phơi sáng.",m.depth,
      m.depthError==null ? "Chưa có độ sâu quan sát." : "Sai lệch "+mentorUnit(m.depthError,"m")+"."],
    ["Điểm trả về LiDAR","Kiểm tra XYZ, cự ly và tia gốc bằng bộ kiểm chứng V2.1.",m.lidar,
      mentorLabels[row.lidar_model_reason] || mentorLabels[row.lidar_status] || "Có bản ghi kiểm chứng điểm trả về."],
    ["Đồng bộ LiDAR–RGB","Kết quả kết hợp hai cảm biến từ audit V2.1.",m.cross,
      m.cross==="PASS" ? "Có điểm LiDAR và pixel RGB cùng Rain ID đạt kiểm chứng." :
        m.cross==="FAIL" ? "Ít nhất một điều kiện đối chiếu không đạt." : "Chưa đủ quan sát hợp lệ ở cả hai cảm biến."],
    ["Độ tin cậy che khuất","Mức bằng chứng độ sâu tại vị trí chiếu trong cảnh.",m.visibility,
      row.status==="PASS" ? "Có căn cứ độ sâu tại neo." : (mentorLabels[row.status] || "Neo không đạt kiểm tra camera.")],
  ];
  const anyFailure=checks.some(check=>check[2]==="FAIL");
  const lead=m.cross==="PASS" ?
    "Rain ID "+row.id+" khớp giữa RGB và điểm LiDAR mô phỏng." :
    m.cross==="FAIL" ? "Rain ID "+row.id+" không đạt đối chiếu LiDAR–RGB." :
      "Rain ID "+row.id+" chưa đủ bằng chứng để xác nhận khớp LiDAR–RGB.";
  const conclusion=mentorNode("p",comparisonOnly ?
    "Dữ liệu gốc để đối chiếu. Buffer bị sửa đã bị QC từ chối." :
    lead,"rain-conclusion rain-tone-"+(comparisonOnly ? "not_verified" : m.cross.toLowerCase()));
  conclusion.dataset.rainValue="conclusion";
  const heading=mentorNode("h4",(comparisonOnly ? "Buffer gốc · " : "")+"Rain ID "+row.id+" · "+row.camera);
  container.append(heading,conclusion);
  if(row.lidar_status==="PASS") {
    container.append(mentorNode("p","Tia xanh nối đầu LiDAR với điểm trả về. Dấu trên ảnh là hình chiếu từ camera ở thời điểm chụp.","muted"));
  }
  if(row.mesh_object_id!=null) {
    const relation = {IN_FRONT:"ở trước bề mặt",BEHIND:"ở sau bề mặt",DEPTH_MARGIN:"gần cùng độ sâu với bề mặt",
      NEAR_SILHOUETTE:"gần đường viền"}[row.mesh_relation];
    if(relation) container.append(mentorNode("p",`Theo camera, hạt ${relation} của vật chèn ID ${row.mesh_object_id}. Chênh độ sâu hạt − mesh: ${mentorUnit(row.rain_minus_mesh_depth_m,"m")}.`,"muted"));
  }
  const projection=mentorTable("Từ hạt 3D tới pixel ảnh",[
    ["Đại lượng","Thông số so sánh cho cùng Rain ID."],["Dự kiến từ 3D","Tính bằng vị trí và hiệu chuẩn camera."],
    ["Quan sát RGB","Đọc từ buffer do renderer tạo."],["Sai lệch / ngưỡng","Sai số và giới hạn của audit hiện tại."],
  ],[
    ["U ngang","Cột pixel, tăng sang phải.",mentorCell(mentorUnit(row.expected_uv?.[0],"px"),"","expected-u"),
      mentorCell(mentorUnit(row.observed_uv?.[0],"px"),"","observed-u"),mentorUnit(m.uvError[0],"px")],
    ["V dọc","Hàng pixel, tăng xuống dưới.",mentorCell(mentorUnit(row.expected_uv?.[1],"px"),"","expected-v"),
      mentorCell(mentorUnit(row.observed_uv?.[1],"px"),"","observed-v"),mentorUnit(m.uvError[1],"px")],
    ["Sai số chiếu 2D","Khoảng cách Euclid từ neo dự kiến tới pixel quan sát.","Neo 3D","Pixel buffer",
      mentorCell(mentorUnit(m.pixelError,"px")+" / "+limits.anchor_px+" px",m.camera,"pixel-error")],
    ["Độ sâu camera tại neo","Chiều Z theo trục quang học tại đầu vệt.",mentorCell(mentorUnit(row.expected_depth_m,"m"),"","anchor-depth"),
      "Xem mẫu độ sâu cùng pixel bên dưới","So độ sâu theo cùng thời điểm dọc vệt"],
    ["Độ sâu tại pixel quan sát","So với Z kỳ vọng tại cùng vị trí dọc vệt phơi sáng.",
      mentorUnit(row.expected_depth_at_observed_m,"m"),mentorCell(mentorUnit(row.observed_depth_m,"m"),"","observed-depth"),
      mentorCell(mentorUnit(m.depthError,"m")+" / "+limits.depth_m+" m"+
        (row.depth_max_m==null ? "" : " · max dọc vệt "+mentorUnit(row.depth_max_m,"m")),m.depth,"depth-error")],
    ["Rain ID","Số nguyên nhận dạng hạt trong trường mưa.",String(row.id),
      mentorCell(row.observed_rain_id==null ? "Chưa có pixel RGB" : String(row.observed_rain_id),m.rainId,"observed-rain-id"),
      mentorStatus(m.rainId)],
  ]);
  const legend=mentorNode("p",null,"rain-legend");
  legend.append(mentorNode("span","□ Khung xanh lam · Điểm chiếu dự kiến từ 3D","rain-expected"),
    mentorNode("span","○ Vòng vàng · Pixel quan sát trong buffer RGB","rain-observed"),
    mentorNode("span","Tia xanh lục trên 3D · Điểm LiDAR mô phỏng đã kiểm chứng","rain-return"));
  container.append(projection,legend,mentorTable("Kết quả từng phép kiểm",[
    ["Phép kiểm","Mỗi hàng đo một điều kiện riêng."],
    ["Trạng thái","Màu xanh là đạt, đỏ là không đạt và vàng là chưa xác minh."],
    ["Diễn giải","Bằng chứng đang có cho hạt được chọn."],
  ],checks.map(([label,tip,code,reason],i)=>[label,tip,
    mentorCell(mentorStatus(code).text,code,"check-"+i),reason])));
  const identity=mentorTable("Thông tin hạt và thời điểm",[
    ["Thông số","Đơn vị được ghi cạnh giá trị."],["Giá trị","Giá trị runtime của snapshot đang được kiểm tra."],
  ],[
    ["Rain ID","Định danh hạt trong cùng Field ID.",String(row.id)],
    ["Field ID","Mã trường mưa; cùng Rain ID ở trường khác là hạt khác.",row.field_id],
    ["Snapshot","Mã bản chụp gắn với buffer đang kiểm chứng.",selection.token],
    ["Camera","Camera đang đọc Rain ID và độ sâu.",row.camera],
    ["Đường kính","Kích thước hạt mô phỏng.",mentorUnit(row.diameter_m*1000,"mm")],
    ["Bán kính","Một nửa đường kính, dùng cho kiểm tra giao cắt tia.",mentorUnit(row.diameter_m*500,"mm")],
    ["Vận tốc (X; Y; Z)","Vận tốc có dấu trong hệ tọa độ thế giới.",mentorVec(row.velocity)+" m/s"],
    ["Thời điểm tham chiếu","Thời điểm gốc của trường mưa.",row.reference_ns ? row.reference_ns+" ns" : row.reference_us+" µs"],
    ["Thời điểm LiDAR","Thời điểm cảm biến LiDAR của snapshot.",row.lidar_ns ? row.lidar_ns+" ns" : row.lidar_us+" µs"],
    ["Thời điểm camera","Thời điểm cảm biến camera được hiệu chuẩn.",row.camera_ns ? row.camera_ns+" ns" : row.camera_us+" µs"],
    ["Camera − LiDAR","Dấu âm nghĩa là camera ghi trước LiDAR.",mentorSigned(m.dt*1e3)+" ms"],
    ["Phơi sáng mô phỏng","Khoảng thời gian vẽ vệt mưa; dùng khi đối chiếu depth theo vệt.",mentorUnit(audit.exposure_ms,"ms")],
  ]);
  const world=mentorTable("Cùng hạt trong hệ tọa độ thế giới (m)",[
    ["Trục","X, Y, Z theo hệ bản đồ nuScenes."],["Tại camera","Vị trí runtime dùng để chiếu camera."],
    ["Tại LiDAR","Vị trí của trường mưa ở thời điểm LiDAR."],["Chênh thô","Camera trừ LiDAR; gồm chuyển động tự nhiên của hạt."],
    ["LiDAR → thời điểm camera","Vị trí trường tại LiDAR, lan truyền theo vận tốc."],["Sai lệch còn lại","Camera trừ vị trí đã lan truyền."],
  ],["X","Y","Z"].map((axis,i)=>[axis,"Trục "+axis+" của hệ thế giới.",
    mentorNum(row.world_camera_xyz[i],11),mentorNum(row.world_lidar_xyz[i],11),mentorSigned(m.motion[i],9),
    mentorNum(m.propagated[i],11),mentorCell(mentorSigned(m.worldError[i],9),m.field,"world-residual-"+i)]));
  const worldEquation=mentorNode("p","P(L→C) = P(L) + v × Δt = ("+mentorVec(row.world_lidar_xyz,11)+
    ") m + ("+mentorVec(row.velocity,10)+") m/s × ("+mentorSigned(m.dt,10)+") s = ("+
    mentorVec(m.propagated,11)+") m. Sai lệch là P(camera) − P(L→C).","rain-equation");
  container.append(identity,world,worldEquation,mentorNode("p",
    "Hai vị trí trong bảng thế giới cùng lấy từ mô hình trường mưa. Phép so này chỉ kiểm tra thời điểm và chuyển động. Điểm trả về trong buffer LiDAR được kiểm tra độc lập bên dưới."));
  if(audit.calibration.timestamp_adjustment_us) {
    container.append(mentorNode("p","Đối chứng đã cộng "+audit.calibration.timestamp_adjustment_us+
      " µs vào thời điểm dùng để chiếu. Phương trình trên dùng chênh lệch thời điểm gốc.","rain-tone-fail"));
  }
  container.append(mentorTable("XYZ theo hệ cảm biến (m)",[
    ["Trục","Trục có gốc và hướng theo riêng từng cảm biến."],
    ["Hạt 3D trong hệ LiDAR","Vị trí trường mưa ở thời điểm LiDAR."],
    ["Hạt 3D trong hệ camera","Vị trí đã đổi hệ dùng để chiếu."],
  ],["X","Y","Z"].map((axis,i)=>[axis,"Trục "+axis+" theo cảm biến.",mentorNum(row.lidar_xyz[i],9),mentorNum(row.camera_xyz[i],9)])),
  mentorNode("p","LiDAR và camera đặt ở vị trí khác nhau, có hướng trục riêng và ghi ở thời điểm khác nhau. Vì vậy XYZ của cùng một hạt có thể khác nhau giữa hai cảm biến."));

  const lidar=mentorTable("Đối chiếu điểm trả về LiDAR mô phỏng",[
    ["Đại lượng","Chỉ điểm đã ghi trong buffer mới được gọi là quan sát LiDAR."],
    ["Giá trị","Số liệu từ bộ kiểm chứng tia V2.1."],
  ],[
    ["XYZ kỳ vọng (X; Y; Z)","Điểm tái dựng trên tia gốc từ giao cắt hình học.",row.lidar_expected_xyz ? mentorVec(row.lidar_expected_xyz,9)+" m" : "Không có giao cắt hợp lệ để tái dựng điểm trả về"],
    ["XYZ buffer (X; Y; Z)","Điểm trả về thực sự ghi trong đầu ra mô phỏng.",row.lidar_return_xyz ? mentorCell(mentorVec(row.lidar_return_xyz,9)+" m",m.lidar) : "Không ghi điểm trả về gắn ID này"],
    ["Sai lệch XYZ","Chuẩn Euclid của XYZ buffer trừ XYZ kỳ vọng.",mentorCell(mentorUnit(row.lidar_xyz_residual_m,"m",9)+" / "+limits.lidar_return_m+" m",m.lidar)],
    ["Khoảng cách hạt đến tia","Khoảng cách vuông góc từ tâm hạt tới tia ứng viên hoặc tia đã ghép.",mentorUnit(row.lidar_perpendicular_m,"m",9)],
    ["Bán kính hạt","Dùng cùng mô hình tia để xác định giao cắt.",mentorUnit(row.diameter_m/2,"m",9)],
    ["Chỉ số tia gốc","Chỉ số từ 0 của tia LiDAR đã ghi; có thể là tia ứng viên.",Number.isInteger(row.lidar_original_ray_index) ? String(row.lidar_original_ray_index) : "Không xác định được tia"],
    ["Cự ly kỳ vọng","Khoảng cách dọc tia được tái dựng.",mentorUnit(row.lidar_expected_range_m,"m",9)],
    ["Cự ly buffer","Chuẩn tọa độ XYZ của điểm đã ghi.",mentorUnit(row.lidar_actual_range_m,"m",9)],
  ]);
  const lidarNote=row.lidar_status==="NOT_DETECTED" ? mentorNode("p",
    "Không ghi điểm trả về cho hạt này. "+(mentorLabels[row.lidar_model_reason] || mentorLabels.NOT_DETECTED)+
      (row.lidar_model_reason ? " ("+row.lidar_model_reason+")" : "")+" Vị trí hạt 3D vẫn lấy từ mô hình mưa.") : null;
  container.append(lidar);
  if(lidarNote) container.append(lidarNote);
  const advanced=mentorDetails("Mở chi tiết kỹ thuật và hiệu chuẩn");
  const c=audit.calibration, k=c.intrinsics_used, original=c.camera.K;
  const native=c.native_dataset;
  advanced.append(mentorNode("p","Bản đồ → camera: đổi vị trí thế giới bằng nghịch đảo của T(bản đồ←xe) × T(xe←camera). "+
    (native ? "Điểm AV2 đã nằm trong hệ xe tại thời điểm sweep. Hai ngoại chuẩn dưới đây mô tả hai đầu LiDAR vật lý." :
      "LiDAR → bản đồ dùng hiệu chuẩn riêng của LiDAR và ego pose tại thời điểm LiDAR.")+
    " Quaternion theo thứ tự w, x, y, z. Tịnh tiến tính bằng mét."));
  advanced.append(mentorTable("Nội chuẩn camera (px)",[
    ["Tham số","Giá trị hiệu chuẩn camera."],["Nội chuẩn gốc","Đọc từ mẫu camera của snapshot."],
    ["dùng khi kiểm tra","Có thể khác nội chuẩn gốc nếu bật đối chứng."],
  ],[
    ["fx","Tiêu cự theo trục ảnh ngang, tính bằng pixel.",mentorNum(original[0][0],12),mentorNum(k[0][0],12)],
    ["fy","Tiêu cự theo trục ảnh dọc, tính bằng pixel.",mentorNum(original[1][1],12),mentorNum(k[1][1],12)],
    ["cx","Tọa độ ngang của tâm chiếu.",mentorNum(original[0][2],12),mentorNum(k[0][2],12)],
    ["cy","Tọa độ dọc của tâm chiếu.",mentorNum(original[1][2],12),mentorNum(k[1][2],12)],
  ]));
  advanced.append(mentorTable("Hiệu chuẩn gốc và vị trí xe",[
    ["Phép đổi hệ","Hiệu chuẩn và ego pose của dữ liệu đang chọn."],["Phép quay (w; x; y; z)","Quaternion đơn vị."],
    ["Tịnh tiến (m)","Vector tịnh tiến trong hệ đích."],
  ],[
    ...(native ? Object.entries(c.lidar.heads).map(([name,pose]) =>
      [name+" → xe","Ngoại chuẩn của một đầu LiDAR vật lý.",mentorVec(pose.rotation,11),mentorVec(pose.translation,11)]) :
      [["LiDAR → xe","Ngoại chuẩn của LiDAR.",mentorVec(c.lidar.calibrated_sensor.rotation,11),mentorVec(c.lidar.calibrated_sensor.translation,11)]]),
    ["Xe → thế giới tại LiDAR","Ego pose của xe tại thời điểm LiDAR.",mentorVec(c.lidar.ego_pose.rotation,11),mentorVec(c.lidar.ego_pose.translation,11)],
    ["Camera → xe","Ngoại chuẩn của camera đang xem.",mentorVec(c.camera.calibrated_sensor.rotation,11),mentorVec(c.camera.calibrated_sensor.translation,11)],
    ["Xe → thế giới tại camera","Ego pose của xe tại thời điểm camera.",mentorVec(c.camera.ego_pose.rotation,11),mentorVec(c.camera.ego_pose.translation,11)],
  ]));
  const [x,y,z]=row.camera_xyz;
  advanced.append(mentorNode("p",row.expected_uv ?
    "U = fx × X/Z + cx = "+mentorNum(k[0][0],10)+" × "+mentorNum(x,10)+"/"+mentorNum(z,10)+" + "+mentorNum(k[0][2],10)+" = "+mentorUnit(row.expected_uv[0],"px")+
    ". V = fy × Y/Z + cy = "+mentorNum(k[1][1],10)+" × "+mentorNum(y,10)+"/"+mentorNum(z,10)+" + "+mentorNum(k[1][2],10)+" = "+mentorUnit(row.expected_uv[1],"px")+"." :
    "Không chiếu thành neo hợp lệ cho camera này.","rain-equation"));
  if(m.pixelError!=null) advanced.append(mentorNode("p","Sai số = √((Uảnh − U3D)² + (Vảnh − V3D)²) = √("+
    mentorNum(m.uvError[0],9)+"² + "+mentorNum(m.uvError[1],9)+"²) = "+mentorUnit(m.pixelError,"px")+".","rain-equation"));
  const glossary=mentorDetails("Giải thích mã trạng thái");
  for(const key of ["ANGULAR_MISS","NOT_DETECTED","OUT_OF_FRAME","UNKNOWN_VISIBILITY","NOT_VERIFIED"]) {
    glossary.append(mentorNode("p",key+" · "+(key==="NOT_VERIFIED" ? "Chưa đủ quan sát để xác nhận phép kiểm." : mentorLabels[key])));
  }
  const raw=mentorDetails("Mở log kỹ thuật thô");
  raw.append(mentorNode("pre",JSON.stringify({selection,control:audit.control,limits,comparison:m,
    observation:row,calibration:c},null,2),"rain-raw"));
  advanced.append(glossary,raw);
  container.append(advanced);
}

function renderObjectMentor(container,row,audit,selection) {
  container.replaceChildren();
  if(!row || !audit || selection?.type!=="object") return;
  const measured=!!row.observed_uv, lidarPoint=row.sample_kind==="lidar_point";
  const depthError=Number.isFinite(row.observed_depth) ? Math.abs(row.observed_depth-row.depth) : null;
  const observationStatus=row.status==="PASS" ? "PASS" : row.status==="FAIL" ? "FAIL" : "NOT_VERIFIED";
  const dt=row.camera_timestamp_ns && row.lidar_timestamp_ns
    ? Number(BigInt(row.camera_timestamp_ns)-BigInt(row.lidar_timestamp_ns))/1e6
    : (row.camera_timestamp_us-row.lidar_timestamp_us)/1e3;
  const scalar=["Thông số","Đơn vị và nguồn dùng cho quan sát."];
  const observed=["Giá trị","Đọc từ phép kiểm của camera đang chọn."];
  container.append(mentorNode("h4","Vật thể ID "+row.id+" · "+selection.camera),
    mentorNode("p",measured ? "Tìm thấy điểm LiDAR thuộc ID này trên mask và depth camera." :
      "Chưa xác minh được pixel RGB tương ứng với mẫu 3D này.",
    "rain-conclusion rain-tone-"+observationStatus.toLowerCase()),
    mentorTable("Kết quả từng phép kiểm",[["Phép kiểm","Mỗi hàng là một nguồn bằng chứng."],["Trạng thái","Trạng thái của quan sát."],["Diễn giải","Thông tin dùng để đối chiếu."]],[
      ["Camera","Pixel khớp với ID trong mask camera.",mentorStatus(observationStatus),
        measured ? "Đã ghi pixel quan sát." : "Chưa có pixel khớp."],
      ["LiDAR","Điểm mẫu được lấy từ cloud theo ID vật thể.",mentorStatus(lidarPoint ? "PASS" : "NOT_VERIFIED"),
        lidarPoint ? "Có điểm cloud theo ID, chưa đánh giá hình học từng tia." : "Hiển thị tâm cuboid, chưa có mẫu cloud được kiểm tra."],
      ["LiDAR–RGB","Kết quả đối chiếu hình học ID và depth hiện có.",mentorStatus(observationStatus),
        measured ? (row.matched??0)+"/"+(row.projected??0)+" điểm chiếu đạt đối chiếu." : "Chưa đủ quan sát từ hai cảm biến."],
      ["Che khuất","Mức bằng chứng theo báo cáo render của cặp vật thể–camera.",row.visibility_status,
        "Trạng thái hình học và độ tin cậy che khuất được báo riêng."],
    ]),mentorTable("Định danh và đồng bộ thời điểm",[scalar,observed],[
      ["Object ID","ID trong snapshot đang xem.",String(row.id)],
      ["Snapshot","Token của cloud và ảnh đang đối chiếu.",selection.token],
      ["Mẫu vật thể","Asset từ bố cục đã duyệt hình học.",row.asset || "Chưa có dữ liệu"],
      ...(row.semantic_class ? [
        ["Lớp ngữ nghĩa","Lớp của cuboid, cloud và ảnh RGB.",row.semantic_class],
        ["SHA-256 GLB","Hash tệp GLB được cả hai bộ dựng sử dụng.",row.mesh_sha256],
        ["Pose","Yaw/pitch/roll theo radian, tỷ lệ của pose.",[row.yaw,row.pitch,row.roll,row.scale].map(v=>mentorNum(v,6)).join(" / ")],
        ["Transform 4 × 4","Ma trận từ mesh đã chuẩn hóa sang LiDAR.",JSON.stringify(row.transform)]
      ] : []),
      ["LiDAR","Thời điểm mẫu LiDAR.",row.lidar_timestamp_ns ? row.lidar_timestamp_ns+" ns" : row.lidar_timestamp_us+" µs"],
      ["Camera","Thời điểm mẫu camera.",row.camera_timestamp_ns ? row.camera_timestamp_ns+" ns" : row.camera_timestamp_us+" µs"],
      ["Camera − LiDAR","Âm nếu camera chụp trước LiDAR.",mentorSigned(dt)+" ms"],
    ]),mentorTable("Tọa độ cùng một mẫu 3D (m)",[
      ["Trục","Gốc và hướng trục phụ thuộc hệ tọa độ."],["World","Từ xyz LiDAR qua ego pose tại timestamp LiDAR."],
      ["LiDAR","Điểm mẫu cloud hoặc tâm cuboid theo hệ LiDAR."],["Camera","Đổi điểm world sang hệ camera tại timestamp camera."],
    ],["X","Y","Z"].map((axis,i)=>[axis,"Trục "+axis,mentorNum(row.world_xyz?.[i],11),
      mentorNum(row.lidar_xyz?.[i],9),mentorNum(row.camera_xyz?.[i],9)])),
    mentorNode("p","Phép chiếu dùng pose cảm biến tại hai thời điểm và giữ cố định điểm world. Chưa có vận tốc điểm vật thể để bù thêm chuyển động."),
    mentorTable("So sánh vị trí trên ảnh",[
      ["Đại lượng","Cùng mẫu điểm thuộc ID đang chọn."],["Dự kiến","Chiếu điểm 3D theo nội chuẩn."],
      ["Quan sát","Mẫu thực trong buffer ảnh."],["Sai lệch","Theo audit vật thể hiện tại."],
    ],[
      ["U ngang","Tọa độ cột pixel.",mentorUnit(row.expected_uv?.[0],"px"),mentorUnit(row.observed_uv?.[0],"px"),
        mentorUnit(measured?Math.abs(row.expected_uv[0]-row.observed_uv[0]):null,"px")],
      ["V dọc","Tọa độ hàng pixel.",mentorUnit(row.expected_uv?.[1],"px"),mentorUnit(row.observed_uv?.[1],"px"),
        mentorUnit(measured?Math.abs(row.expected_uv[1]-row.observed_uv[1]):null,"px")],
      ["Sai số chiếu","Khoảng cách Euclid trong ảnh.","Tọa độ chiếu","Pixel quan sát",mentorUnit(row.error_px,"px")],
      ["Độ sâu","Độ sâu trên trục quang học.",mentorUnit(row.depth,"m"),mentorUnit(row.observed_depth,"m"),
        mentorUnit(depthError,"m")+" / "+audit.object_depth_tolerance_m+" m"],
    ]));
  const details=mentorDetails("Hiệu chuẩn, công thức và log kỹ thuật");
  const k=audit.calibration?.camera.K, xyz=row.camera_xyz;
  if(k && xyz?.[2]>0) {
    const [x,y,z]=xyz;
    details.append(mentorNode("p","U = fx × X/Z + cx = "+mentorNum(k[0][0],10)+" × "+mentorNum(x,10)+"/"+
      mentorNum(z,10)+" + "+mentorNum(k[0][2],10)+". V = fy × Y/Z + cy = "+mentorNum(k[1][1],10)+" × "+
      mentorNum(y,10)+"/"+mentorNum(z,10)+" + "+mentorNum(k[1][2],10)+".","rain-equation"));
  }
  details.append(mentorNode("pre",JSON.stringify({selection,observation:row,
    depthToleranceM:audit.object_depth_tolerance_m,calibration:audit.calibration},null,2),"rain-raw"));
  container.append(details);
}
