import os
import subprocess
import ezdxf
import json
import math
from pathlib import Path
from ezdxf import bbox
from ezdxf.units import decode

# ==========================================
# 1. 기하학 연산 및 DXF 파싱 유틸리티 함수
# ==========================================
def get_bounding_box(entity):
    ext = bbox.extents([entity])
    # extmin이 존재하고 None이 아닌지 직접 확인
    if hasattr(ext, 'extmin') and ext.extmin is not None:
        return {
            "x1": round(ext.extmin.x, 4),
            "y1": round(ext.extmin.y, 4),
            "x2": round(ext.extmax.x, 4),
            "y2": round(ext.extmax.y, 4)
        }
    return None

def calc_length(start, end):
    return round(math.hypot(end.x - start.x, end.y - start.y), 4)

def calc_angle(start, end):
    return round(math.degrees(math.atan2(end.y - start.y, end.x - start.x)) % 360, 4)

def parse_dxf_to_json(file_path, output_path):
    try:
        doc = ezdxf.readfile(file_path)
        msp = doc.modelspace()
        
        # 도면 단위 추출 로직 보완
        insunits = doc.header.get('$INSUNITS', 0)
        try:
            unit_info = decode(insunits)
            # 유닛 정보가 객체면 .name을 쓰고, 이미 문자열이면 그대로 사용
            drawing_unit = unit_info.name.lower() if hasattr(unit_info, 'name') else str(unit_info).lower()
        except:
            drawing_unit = "unknown"
        
        layer_entity_counts = {}
        for entity in msp:
            layer_name = entity.dxf.layer
            layer_entity_counts[layer_name] = layer_entity_counts.get(layer_name, 0) + 1
            
        layers_data = []
        for layer in doc.layers:
            layers_data.append({
                "name": layer.dxf.name,
                "entity_count": layer_entity_counts.get(layer.dxf.name, 0),
                "is_on": layer.is_on(),
                "is_locked": layer.is_locked(),
                "color": str(layer.dxf.color),
                "linetype": layer.dxf.linetype
            })
            
        entities_data = []
        for entity in msp:
            # 기본 엔티티 정보
            ent_dict = {
                "handle": entity.dxf.handle,
                "type": entity.dxftype(),
                "layer": entity.dxf.layer,
                "bbox": get_bounding_box(entity)
            }
            
            etype = entity.dxftype()
            
            # 타입별 상세 정보 추출
            if etype == 'LINE':
                ent_dict["start"] = {"x": round(entity.dxf.start.x, 4), "y": round(entity.dxf.start.y, 4)}
                ent_dict["end"] = {"x": round(entity.dxf.end.x, 4), "y": round(entity.dxf.end.y, 4)}
                ent_dict["length"] = calc_length(entity.dxf.start, entity.dxf.end)
                ent_dict["angle"] = calc_angle(entity.dxf.start, entity.dxf.end)
            elif etype == 'CIRCLE':
                ent_dict["center"] = {"x": round(entity.dxf.center.x, 4), "y": round(entity.dxf.center.y, 4)}
                ent_dict["radius"] = round(entity.dxf.radius, 4)
            elif etype in ('MTEXT', 'TEXT'):
                ent_dict["text"] = entity.text if hasattr(entity, 'text') else entity.dxf.text
                ent_dict["insert_point"] = {"x": round(entity.dxf.insert.x, 4), "y": round(entity.dxf.insert.y, 4)}
            elif etype == 'ARC':
                ent_dict["center"] = {"x": round(entity.dxf.center.x, 4), "y": round(entity.dxf.center.y, 4)}
                ent_dict["radius"] = round(entity.dxf.radius, 4)
                ent_dict["start_angle"] = round(entity.dxf.start_angle, 4)
                ent_dict["end_angle"] = round(entity.dxf.end_angle, 4)
                
            entities_data.append(ent_dict)

        final_data = {
            "drawing_unit": drawing_unit,
            "layer_count": len(layers_data),
            "entity_count": len(entities_data),
            "layers": layers_data,
            "entities": entities_data
        }

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(final_data, f, indent=4, ensure_ascii=False)
            
        return True
    except Exception as e:
        print(f"[-] 파싱 실패 ({file_path.name}): {e}")
        return False

# ==========================================
# 2. ODA Converter를 이용한 변환 및 통합 파이프라인
# ==========================================
def process_dwg_pipeline(input_folder, temp_dxf_folder, output_json_folder, oda_path):
    # 폴더 준비 (없으면 생성)
    Path(temp_dxf_folder).mkdir(parents=True, exist_ok=True)
    Path(output_json_folder).mkdir(parents=True, exist_ok=True)
    
    # 1단계: DWG -> DXF 변환 (ODA Converter 실행)
    print("[*] 1단계: DWG 파일을 DXF로 일괄 변환 시작...")
    # 명령어 인자: [프로그램경로] [입력폴더] [출력폴더] [출력버전] [출력포맷] [하위폴더포함여부(0/1)] [오류체크(0/1)] [필터]
    oda_command = [
        oda_path,
        os.path.abspath(input_folder),
        os.path.abspath(temp_dxf_folder),
        "ACAD2018",  # 2018 버전 호환 (대부분의 파일 커버 가능)
        "DXF",
        "0", "1", "*.dwg"
    ]
    
    try:
        subprocess.run(oda_command, check=True)
        print("[+] DXF 변환 완료.\n")
    except subprocess.CalledProcessError as e:
        print(f"[-] ODA Converter 실행 중 오류 발생: {e}")
        return
    except FileNotFoundError:
        print(f"[-] ODA Converter를 찾을 수 없습니다. 경로를 확인해주세요: {oda_path}")
        return

    # 2단계: DXF -> JSON 추출
    print("[*] 2단계: 변환된 DXF 파일에서 JSON 데이터 추출 시작...")
    dxf_files = list(Path(temp_dxf_folder).glob("*.dxf"))
    
    if not dxf_files:
        print("[-] 처리할 DXF 파일이 없습니다. DWG 변환이 제대로 되었는지 확인하세요.")
        return

    success_count = 0
    for file_path in dxf_files:
        json_filename = file_path.stem + ".json"
        json_output_path = Path(output_json_folder) / json_filename
        
        print(f"  -> 추출 중: {file_path.name}")
        if parse_dxf_to_json(file_path, json_output_path):
            success_count += 1
            
    print(f"\n[+] 작업 완료! (총 {len(dxf_files)}개 중 {success_count}개 성공)")
    print(f"[+] 최종 JSON 저장 위치: {os.path.abspath(output_json_folder)}")

# ==========================================
# 실행 블록
# ==========================================
if __name__ == "__main__":
    ODA_EXE_PATH = "/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter"
    
    # 아예 전체 경로를 다 적어버립니다.
    INPUT_DWG_DIR = "/Users/kimjiwoo/Documents/SKN23-FINAL-2TEAM/backend/tests/dwg_files"       
    TEMP_DXF_DIR = "/Users/kimjiwoo/Documents/SKN23-FINAL-2TEAM/temp_dxf"         
    OUTPUT_JSON_DIR = "/Users/kimjiwoo/Documents/SKN23-FINAL-2TEAM/output_json"   
    
    process_dwg_pipeline(INPUT_DWG_DIR, TEMP_DXF_DIR, OUTPUT_JSON_DIR, ODA_EXE_PATH)