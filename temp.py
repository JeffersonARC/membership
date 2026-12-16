a = '''first_name,middle_initial,last_name,suffix,callsign,license_class,address,city,state,zip,occupation,arrl_member,spouse_name,email,cell_phone,home_phone,birthday,nal_issued,do_not_share_contact,membership_class,family_members,family_member_names,interest_ares,interest_arrl_field_day,interest_contesting,interest_cw_morse_code,interest_digital_modes,interest_dxing,interest_education,interest_fox_hunting,interest_hf_ssb,interest_open_house,interest_presentations,interest_satellite_dxing,interest_special_events,interest_vec_ve,interest_vhf_uhf_repeaters,interest_weekly_nets,interest_working_with_youth,interest_other,interest_other_text'''

b = '''callsign,first_name,middle_initial,last_name,suffix,license_class,address,occupation,arrl_member,city,state,zip,birthday,spouse_name,cell_phone,home_phone,email,nal_issued,do_not_share_contact,membership_class,family_members,family_member_names,interest_ares,interest_arrl_field_day,interest_contesting,interest_cw_morse_code,interest_digital_modes,interest_dxing,interest_education,interest_fox_hunting,interest_hf_ssb,interest_open_house,interest_presentations,interest_satellite_dxing,interest_special_events,interest_vec_ve,interest_vhf_uhf_repeaters,interest_weekly_nets,interest_working_with_youth,interest_other,interest_other_text'''

print(f"Columns in a but not in b: {set(a.split(',')) - set(b.split(','))}")
print(f"Columns in b but not in a: {set(b.split(',')) - set(a.split(','))}")

'''
curl.exe -s -u "YOUR_CLIENT_ID:YOUR_SECRET" -d "grant_type=client_credentials" https://api-m.sandbox.paypal.com/v1/oauth2/token
'''