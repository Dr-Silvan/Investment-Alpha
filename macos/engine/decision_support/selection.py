"""Signal inbox selection never promotes an unrelated watchlist strategy."""
def select_event_document(item,event_id):
    documents=[d for d in item['strategy_documents'] if d['source_strategy']['original_event_id']==event_id and d['source_strategy']['trigger']]
    if not documents:
        raise ValueError('선택한 원본 신호와 연결된 분석이 없습니다. 재구성 결과로 대체하지 않습니다.')
    item['strategy_documents']=documents
    item.update(documents[0])
    item['selected_event_id']=event_id
    return item
