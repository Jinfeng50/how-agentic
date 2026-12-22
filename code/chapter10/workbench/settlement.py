"""A reusable CSV task contract; checks run outside model-generated code."""
import base64
import csv
from decimal import Decimal
import io
import re
import zipfile

BRIEF = '''根据 input/materials/orders.csv 生成放映室的收入汇总。
每行是一个唯一订单。只统计 paid 状态；cancelled、pending 不参与收入。
按 screening 分组，amount 是人民币十进制金额，使用 Decimal，不能用浮点近似。
交付 output/summary.csv（列名 screening,paid_orders,revenue，金额两位小数），
output/report.md（解释规则与排除的订单），output/summarize.py（可重新运行）。
脚本用法：python summarize.py 输入CSV 输出CSV；只能使用 Python 标准库。
先读取材料，实际运行生成的脚本并核对总额，再完成交付。'''


def material(session='weekday'):
    # Constructed order materials, not real customer records or measured results.
    rows = [('A01','午后场','paid','39.90'),('A02','午后场','cancelled','39.90'),
            ('A03','晚间场','paid','59.80'),('A04','晚间场','pending','29.90'),
            ('A05','午后场','paid','0.10'),('A06','午后场','paid','0.20')]
    if session == 'weekend':
        rows = [('B01','家庭场','paid','120.00'),('B02','家庭场','paid','80.50'),
                ('B03','午夜场','pending','45.00'),('B04','午夜场','paid','45.00'),
                ('B05','家庭场','cancelled','120.00'),('B06','午夜场','paid','0.05')]
    stream=io.StringIO(newline='');writer=csv.writer(stream)
    writer.writerow(['order_id','screening','status','amount']);writer.writerows(rows)
    return {'name':'orders.csv','data':base64.b64encode(stream.getvalue().encode()).decode()}


def expected(source):
    totals={}
    for row in csv.DictReader(io.StringIO(source)):
        if row['status']!='paid':continue
        count,amount=totals.get(row['screening'],(0,Decimal('0')))
        totals[row['screening']]=(count+1,amount+Decimal(row['amount']))
    return {key:(n,format(amount,'.2f')) for key,(n,amount) in totals.items()}


def parse_summary(source):
    """Validate the required CSV shape and decimal format without rounding."""
    reader = csv.DictReader(io.StringIO(source.removeprefix('\ufeff')), strict=True)
    if reader.fieldnames != ['screening', 'paid_orders', 'revenue']:
        raise ValueError('Invalid settlement CSV header')
    actual = {}
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError('Invalid settlement CSV row')
        key = row['screening']
        revenue = row['revenue']
        if key in actual or not re.fullmatch(r'-?[0-9]+[.][0-9]{2}', revenue):
            raise ValueError('Invalid settlement group or amount format')
        actual[key] = (int(row['paid_orders']), format(Decimal(revenue), '.2f'))
    return actual


def check_archive(task,data):
    source=next(item for item in task['attachments'] if item['name']=='orders.csv')
    wanted=expected(base64.b64decode(source['data']).decode('utf-8-sig'))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            actual=parse_summary(archive.read('summary.csv').decode('utf-8-sig'))
            files_present=all(archive.read(name).strip() for name in ['report.md','summarize.py'])
        passed=actual==wanted and bool(files_present)
        return {'passed':passed,'scope':'CSV 分组、订单数、金额及交付文件检查',
                'expected':wanted,'actual':actual,'files_present':bool(files_present)}
    except (KeyError,ValueError,ArithmeticError,UnicodeError,csv.Error,zipfile.BadZipFile) as error:
        return {'passed':False,'scope':'CSV 交付检查','error':type(error).__name__}
