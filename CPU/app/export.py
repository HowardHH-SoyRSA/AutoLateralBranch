"""Native local Excel export used by the desktop application and CLI."""
from __future__ import annotations
from pathlib import Path
import re
from common import VERSION,writing,timestamp


def row_key(image,branch):
    return f"{image['key']}-{int(branch['id']):03d}"


def usable(q):
    return q.get('angle') is not None and q['state'] in ('Automatic','Accepted','Adjusted')


def counts(doc):
    rows=doc.get('items',[])
    return dict(angles=sum(q.get('angle') is not None and q['state']!='Excluded' for q in rows),
                usable=sum(usable(q) for q in rows),
                check=sum(q['state']=='Check' for q in rows),
                excluded=sum(q['state']=='Excluded' for q in rows),
                extended=sum(max(q.get('extension_mm') or [0])>0 and q['state']!='Excluded' for q in rows))


def clean_text(x):
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]',' ',str(x))[:32760]


def formats(ws,columns,records,freeze='B2',tab='106E68',filterable=True):
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.dimensions import ColumnDimension
    headfont=Font(name='Calibri',size=11,color='FFFFFF',bold=True)
    headfill=PatternFill('solid',fgColor=tab)
    headalign=Alignment(vertical='center',wrap_text=True)
    numalign=Alignment(horizontal='right',vertical='center')
    txtalign=Alignment(horizontal='left',vertical='center')
    wrapped=Alignment(horizontal='left',vertical='center',wrap_text=True)
    normal=Font(name='Calibri',size=11,color='172F39')
    dark=Font(name='Calibri',size=11,bold=True,color='064F4F')
    accent=Font(name='Calibri',size=11,bold=True,color='884006')
    even=PatternFill('solid',fgColor='F1F6F7')
    alert=PatternFill('solid',fgColor='FFF1D7')
    grey=PatternFill('solid',fgColor='E2E8EE')
    green=PatternFill('solid',fgColor='DDF5EB')
    ws.sheet_view.showGridLines=False
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.sheet_properties.tabColor=tab
    ws.sheet_view.zoomScale=90
    ws.freeze_panes=freeze
    ws.page_setup.orientation='landscape'
    ws.page_setup.fitToWidth=1
    ws.page_setup.fitToHeight=0
    ws.print_title_rows='1:1'
    ws.row_dimensions[1].height=34
    for j,(title,width,kind) in enumerate(columns,1):
        ws.column_dimensions[get_column_letter(j)].width=width
        cell=ws.cell(1,j,title);cell.font=headfont;cell.fill=headfill;cell.alignment=headalign
    for k,values in enumerate(records,2):
        if len(values)!=len(columns):raise ValueError('Incorrect results row length.')
        height=21
        for j,(v,(_,width,kind)) in enumerate(zip(values,columns),1):
            cell=ws.cell(k,j)
            if v is not None:
                if isinstance(v,str):
                    cell.value=clean_text(v);cell.data_type='s'
                else:cell.value=v
            cell.font=dark if kind in ('key','focus','answer') else normal
            cell.alignment=txtalign
            if k%2==1:cell.fill=even
            if kind in ('angle','focus','answer','mm','px','score','count','dpi','time'):
                cell.number_format={'angle':'0.000','focus':'0.000','answer':'0.000',
                    'mm':'0.000','px':'0.00','score':'0.000','dpi':'0.0000',
                    'time':'0.00','count':'0'}[kind]
                cell.alignment=numalign
            if kind=='state':
                if v in ('Check','Error','Pending'):
                    cell.font=accent;cell.fill=alert
                if v in ('Accepted','Adjusted'):cell.fill=green
                if v=='Excluded':cell.fill=grey
            if kind=='long':
                cell.alignment=wrapped
                height=max(height,min(95,16*((len(v or '')//max(4,int(width*.83)))+1)+6))
        ws.row_dimensions[k].height=height
    if filterable and ws.max_row>1:ws.auto_filter.ref=ws.dimensions
    ws.oddFooter.center.text='BranchAngle   |   &A   |   &P / &N'


def workbook(path,config,documents):
    # Imported only in the worker. No Excel automation, web service or macro.
    from openpyxl import Workbook
    wb=Workbook()
    wb.properties.creator='BranchAngle'
    wb.properties.title='Arabidopsis branch angles'
    angles=wb.active;angles.title='Angles'
    images=wb.create_sheet('Images')
    geometry=wb.create_sheet('Geometry')
    protocol=wb.create_sheet('Protocol')
    rows=[];pics=[];coords=[]
    def col(labels):
        return [(title,int(width),kind) for title,width,kind in labels]
    for spec in config['images']:
        key=spec['key']
        d=documents.get(key,{})
        count=counts(d)
        meta=d.get('scale',{})
        orig={v['id']:v for v in d.get('automatic',[])}
        dims=d.get('size') or [None,None]
        origin=d.get('overlay',{}).get('origin_xy',[None,None])
        surface=d.get('profile',{}).get('surface',{})
        decision=d.get('profile',{}).get('orientation')
        source='Manual' if spec['rotation'] else 'As supplied'
        if decision:source='Unclear' if decision['uncertain'] else 'Automatic'
        if d.get('state')!='Complete':source=''
        pics.append([key,spec['name'],spec['sample'],d.get('state','Pending'),count['angles'],count['usable'],
                     count['check'],count['extended'],count['excluded'],meta.get('px_mm'),meta.get('source'),
                     d.get('rotation',spec['rotation']),*dims,*origin,d.get('file',''),d.get('source_sha256',''),
                     d.get('seconds'),spec['path'],d.get('message',''),d.get('revised',0),
                     'Yes' if surface.get('color_key') else 'No','Yes' if surface.get('debris_filter') else 'No',
                     meta.get('note',''),source,d.get('execution',{}).get('device',d.get('gpu','')).upper(),
                     d.get('execution',{}).get('threads'),d.get('execution',{}).get('torch','')])
        for item in d.get('items',[]):
            v=item
            code=row_key(spec,item)
            e=v.get('extension_mm') or [None,None]
            a=v.get('angle') if v['state']!='Excluded' else None
            src=orig.get(v['id'],v if v.get('origin')!='Added' else {})
            rows.append([code,spec['sample'],spec['name'],v['id'],a,v['state'],a if usable(v) else None,
                         v['method'],max(e) if e[0] is not None else None,
                         ' · '.join(v.get('reasons',[])),v.get('note',''),v.get('origin'),
                         src.get('angle'),src.get('visible_angle'),src.get('clear_angle'),
                         src.get('contact_angle'),src.get('spread'),v.get('confidence'),
                         key,d.get('file','')])
            tangents=v.get('tangents') or [[None,None],[None,None]]
            guides=[z for edge in v.get('manual_support',[]) for point in edge for z in point]
            contacts=[z for point in v.get('manual_contacts',[]) for z in point]
            coords.append([code,key,v['id'],v['state'],*v['vertex'],*v['center'],meta['px_mm']*5,
                       *tangents[0],*tangents[1],*e,*(src.get('support_mm') or [None,None]),
                       *(src.get('observed') or [None,None]),*(src.get('clear_vertex') or [None,None]),
                       *(src.get('fitted_center') or [None,None]),*(src.get('contact_center') or [None,None]),
                       src.get('shift_mm'),src.get('residual_mm'),src.get('peak'),src.get('ring_response'),
                       d.get('profile',{}).get('gap_mm'),src.get('threshold'),*(v.get('crossed_mm') or [None,None]),
                       *(guides or [None]*8),*(contacts or [None]*4)])
    formats(angles,col([
        ('Branch key',16,'key'),('Sample',28,'text'),('Source image',33,'text'),('ID',8,'count'),
        ('Angle (°)',14,'focus'),('Status',16,'state'),('Ready (°)',14,'answer'),('Method',22,'text'),
        ('Longest extension (mm)',18,'mm'),('Review reasons',45,'long'),('Review note',39,'long'),
        ('Origin',15,'text'),('First result (°)',15,'angle'),('Visible (°)',15,'angle'),
        ('Clear (°)',14,'angle'),('Contact (°)',15,'angle'),('Extension spread (°)',19,'angle'),
        ('Fit score',13,'score'),('Image key',14,'text'),('Annotated image',46,'text')]),rows,'C2')
    formats(images,col([
        ('Image key',14,'key'),('Source image',36,'text'),('Sample',27,'text'),('Status',15,'state'),
        ('Measured',13,'count'),('Ready',11,'count'),('Check',11,'count'),('Extended',12,'count'),
        ('Excluded',12,'count'),('Pixels per mm',16,'dpi'),('Scale source',19,'text'),
        ('Clockwise rotation (°)',18,'count'),('Width (px)',14,'count'),('Height (px)',14,'count'),
        ('Left margin (px)',17,'count'),('Top margin (px)',17,'count'),('Annotated image',55,'text'),
        ('Source SHA-256',72,'text'),('Elapsed (s)',15,'time'),('Input path',72,'text'),('Notes',50,'long'),
        ('Revision',14,'count'),('Color key',14,'text'),('Debris filter',14,'text'),
        ('Calibration note',48,'long'),('Orientation',18,'text'),('Device',35,'text'),
        ('CPU threads',15,'count'),('PyTorch',20,'text')]),pics,'C2','295668')
    xy=['Junction X','Junction Y','Center X','Center Y','Radius','Tangent 1 X','Tangent 1 Y','Tangent 2 X','Tangent 2 Y']
    xy2=['Visible X','Visible Y','Clear X','Clear Y','Fitted center X','Fitted center Y','Contact center X','Contact center Y']
    formats(geometry,col([
        ('Branch key',16,'key'),('Image key',14,'text'),('ID',8,'count'),('Status',15,'state')]+
        [(t+' (px)',17,'px') for t in xy]+[
        ('Arm 1 extension (mm)',20,'mm'),('Arm 2 extension (mm)',20,'mm'),
        ('Initial support 1 (mm)',18,'mm'),('Initial support 2 (mm)',18,'mm')]+
        [(t+' (px)',18,'px') for t in xy2]+[
        ('Projected shift (mm)',17,'mm'),('Fit residual (mm)',17,'mm'),
        ('Junction response',17,'score'),('Circle response',17,'score'),
        ('Nominal clearance (mm)',18,'mm'),('Edge threshold',16,'count'),
        ('Tangent 1 in tissue (mm)',20,'mm'),('Tangent 2 in tissue (mm)',20,'mm')]+
        [(f'Guide {arm} {point} {axis} (px)',19,'px') for arm in (1,2) for point in ('start','cut') for axis in 'XY']+
        [(f'Guide {arm} contact {axis} (px)',19,'px') for arm in (1,2) for axis in 'XY']),coords,'B2','445F75')
    notes=[
        ('Purpose','Measurements of lateral branch openings on upright, calibrated specimen scans.'),
        ('Created',timestamp()),('Run',config['id']),('Application','BranchAngle '+config.get('version',VERSION)),
        ('Model',config['model']['name']),('Model SHA-256',config['model']['sha256']),
        ('Initial method',config['method']),('Diameter','10.000 mm. The fitted circle always has a radius of 5.000 mm.'),
        ('Equation','The angle equals twice the arcsine of the radius divided by the distance from junction to center, in degrees.'),
        ('Visible junction','Use the observed inner fork. Fit with a small optical margin calibrated on development scans.'),
        ('Clear tangents','Move the intersection to clear an encroaching shoulder. The circle stays fixed.'),
        ('Edge contact','Fit to the smoothed tissue boundaries with zero optical margin.'),
        ('Angle','The current result, including provisional measurements. Empty if excluded or unresolved.'),
        ('Ready','Includes automatic unflagged results, accepted results and manual adjustments. Review Check rows before using them.'),
        ('Review','Check identifies a possible problem. Accept, correct or exclude these rows in the desktop review workspace.'),
        ('All alternatives','First result, Visible, Clear and Contact refer to the original automatic analysis, before any edits.'),
        ('Coordinates','Pixel centers from the top-left of the oriented source image, starting at zero. X increases right and Y down. Add Images margins to locate them on the annotated PNG.'),
        ('Orientation','Images gives the clockwise turn after EXIF orientation. Manual turns take precedence. Unclear means no additional turn was applied. Check that all stems point upward.'),
        ('Junction','A rose pointer aims at the inner branching point. Its exact position is in Geometry. The foreground mask always takes priority over annotation ink.'),
        ('Tangent crossing','Lengths along each tangent that intersect the cleaned foreground, omitting the first working pixel at the junction. Such results are flagged for review.'),
        ('Arms','Arms 1 and 2 follow the two inner boundaries in contour order. Positive extension means the fit used an extrapolated terminal segment.'),
        ('Manual guides','Two points per arm define the inner edge near the cut. The fixed circle contacts these lines. The angle still uses the chosen junction. Guide order follows the clicks.'),
        ('Initial diagnostics','Support lengths, visible and projected locations, alternate centers, residuals, network responses, optical clearance and thresholds describe the initial automatic fit.'),
        ('Imaging aids','Color key identifies a normalized colored or gray background. Debris filter suppresses small gray spots before fitting. Inspect the original when using either option.'),
        ('Extension spread','Range across alternate terminal windows for difficult extensions. This measures sensitivity to the selected edge segment.'),
        ('Fit score','A ranking score combining network responses and geometric agreement. It is not a probability of correctness.'),
        ('Identity','Branch keys are unique within this run. Use the image key and the ID printed on the PNG. Source filenames are unchanged.'),
        ('Sample labels','Automatic sample names come from filenames. Verify them before analysis.'),
        ('Provenance','The data folder contains immutable automatic results and a record of review changes. Full precision is retained.'),
    ]
    formats(protocol,[('Field',28,'key'),('Description',98,'long')],notes,'B2','244B52',False)
    with writing(path) as temp:wb.save(temp)
    wb.close()
