"""Build the advisory set: information units, critical bundles, deterministic checks.

Health units paraphrase public WHO/IMCI-style guidance. Agricultural rates, intervals and
pre-harvest intervals are label-STYLE illustrative values for a pilot study, not product advice.

Unit syntax: (role, english_text, checks[, weight])
  role 'c' = critical (belongs to the advisory's bundle), 'o' = optional (weight 1..3)
  checks: "N@concept" number N within a window of a concept word, "@concept", or "N".
Advisories with two critical bundles mark the second bundle's units with role 'c2'.
"""
import json, os

H = "health"; A = "agri"

ADV = [
 # ---------------- HEALTH ----------------
 ("H01", H, "ORS for diarrhoea, child under 2", [
   ("c", "Give ORS to a child with diarrhoea after each loose stool.", ["@ors", "@stool"]),
   ("c", "Mix 1 ORS sachet in 1 litre of clean water.", ["1@sachet", "1@litre"]),
   ("c", "Give 50 to 100 ml each time.", ["50", "100@ml"]),
   ("c", "This amount is for children under 2 years.", ["2@years"]),
   ("o", "Keep breastfeeding during diarrhoea.", ["@breastfeed"], 3),
   ("o", "Throw away mixed ORS after 24 hours.", ["24@hours"], 2),
   ("o", "ORS replaces water and salts the body loses.", [], 1)]),
 ("H02", H, "ORS for diarrhoea, child 2 to 10", [
   ("c", "Give ORS to a child with diarrhoea after each loose stool.", ["@ors", "@stool"]),
   ("c", "Mix 1 ORS sachet in 1 litre of clean water.", ["1@sachet", "1@litre"]),
   ("c", "Give 100 to 200 ml each time.", ["100", "200@ml"]),
   ("c", "This amount is for children aged 2 to 10 years.", ["2", "10@years"]),
   ("o", "Keep giving food during diarrhoea.", ["@food"], 2),
   ("o", "If the child vomits, wait 10 minutes and give slowly.", ["10@minutes"], 2),
   ("o", "ORS replaces water and salts the body loses.", [], 1)]),
 ("H03", H, "Zinc, infant 2 to 6 months", [
   ("c", "Give zinc to a child with diarrhoea.", ["@zinc"]),
   ("c", "Give 10 mg of zinc once a day.", ["10@mg"]),
   ("c", "Continue for 10 days even after diarrhoea stops.", ["10@days"]),
   ("c", "This dose is for babies under 6 months.", ["6@months"]),
   ("o", "Dissolve the tablet in a little breast milk or clean water.", ["@breastfeed"], 2),
   ("o", "Zinc makes diarrhoea shorter and less severe.", [], 1)]),
 ("H04", H, "Zinc, child 6 months to 5 years", [
   ("c", "Give zinc to a child with diarrhoea.", ["@zinc"]),
   ("c", "Give 20 mg of zinc once a day.", ["20@mg"]),
   ("c", "Continue for 10 days even after diarrhoea stops.", ["10@days"]),
   ("c", "This dose is for children aged 6 months to 5 years.", ["6@months", "5@years"]),
   ("o", "Also give ORS after each loose stool.", ["@ors"], 3),
   ("o", "Zinc protects against diarrhoea in the next months.", [], 1)]),
 ("H05", H, "Malaria ACT, 5 to 14 kg", [
   ("c", "Treat confirmed malaria with artemether-lumefantrine (ACT).", ["@act"]),
   ("c", "Give 1 tablet per dose.", ["1@tablet"]),
   ("c", "Give 2 doses a day for 3 days.", ["2@times", "3@days"]),
   ("c", "This dose is for a child weighing 5 to 14 kg.", ["5", "14@kg"]),
   ("o", "Give each dose with milk or food.", ["@food"], 2),
   ("o", "Finish all 6 doses even if the child feels better.", ["6"], 3),
   ("o", "If the child vomits within 1 hour, repeat the dose.", ["1@hours"], 2)]),
 ("H06", H, "Malaria ACT, 15 to 24 kg", [
   ("c", "Treat confirmed malaria with artemether-lumefantrine (ACT).", ["@act"]),
   ("c", "Give 2 tablets per dose.", ["2@tablet"]),
   ("c", "Give 2 doses a day for 3 days.", ["2@times", "3@days"]),
   ("c", "This dose is for a child weighing 15 to 24 kg.", ["15", "24@kg"]),
   ("o", "Give each dose with milk or food.", ["@food"], 2),
   ("o", "Finish all 6 doses even if the child feels better.", ["6"], 3),
   ("o", "Return to the clinic if fever continues after 3 days.", ["@clinic"], 2)]),
 ("H07", H, "Malaria ACT, 25 to 34 kg", [
   ("c", "Treat confirmed malaria with artemether-lumefantrine (ACT).", ["@act"]),
   ("c", "Give 3 tablets per dose.", ["3@tablet"]),
   ("c", "Give 2 doses a day for 3 days.", ["2@times", "3@days"]),
   ("c", "This dose is for a person weighing 25 to 34 kg.", ["25", "34@kg"]),
   ("o", "Take each dose with milk or food.", ["@food"], 2),
   ("o", "Finish all 6 doses even if you feel better.", ["6"], 3)]),
 ("H08", H, "Malaria ACT, 35 kg and above", [
   ("c", "Treat confirmed malaria with artemether-lumefantrine (ACT).", ["@act"]),
   ("c", "Take 4 tablets per dose.", ["4@tablet"]),
   ("c", "Take 2 doses a day for 3 days.", ["2@times", "3@days"]),
   ("c", "This dose is for adults and anyone 35 kg or more.", ["35@kg"]),
   ("o", "Take each dose with milk or food.", ["@food"], 2),
   ("o", "Finish all 24 tablets even if you feel better.", ["24@tablet"], 3),
   ("o", "Pregnant women should see a health worker first.", ["@pregnant"], 2)]),
 ("H09", H, "Amoxicillin for pneumonia, 2 to 12 months", [
   ("c", "Treat fast-breathing pneumonia with amoxicillin.", ["@amoxicillin"]),
   ("c", "Give 1 tablet of 250 mg per dose.", ["1@tablet", "250@mg"]),
   ("c", "Give 2 times a day for 5 days.", ["2@times", "5@days"]),
   ("c", "This dose is for babies aged 2 to 12 months.", ["2", "12@months"]),
   ("o", "Dissolve the tablet in a little clean water.", [], 1),
   ("o", "Finish all doses even if the child improves.", [], 3),
   ("o", "Return at once if the child cannot drink.", ["@drink"], 3)]),
 ("H10", H, "Amoxicillin for pneumonia, 1 to 5 years", [
   ("c", "Treat fast-breathing pneumonia with amoxicillin.", ["@amoxicillin"]),
   ("c", "Give 2 tablets of 250 mg per dose.", ["2@tablet", "250@mg"]),
   ("c", "Give 2 times a day for 5 days.", ["2@times", "5@days"]),
   ("c", "This dose is for children aged 1 to 5 years.", ["1", "5@years"]),
   ("o", "Finish all doses even if the child improves.", [], 3),
   ("o", "Return at once if breathing gets harder.", ["@breathing"], 3)]),
 ("H11", H, "Paracetamol for adult fever", [
   ("c", "For fever or pain in adults, take paracetamol.", ["@paracetamol"]),
   ("c", "Take 2 tablets of 500 mg per dose.", ["2@tablet", "500@mg"]),
   ("c", "Wait at least 6 hours between doses.", ["6@hours"]),
   ("c", "Do not take more than 4 doses in 24 hours.", ["4", "24@hours"]),
   ("o", "Drink plenty of water.", ["@water"], 1),
   ("o", "See a health worker if fever lasts more than 2 days.", ["2@days"], 3)]),
 ("H12", H, "Iron and folic acid in pregnancy", [
   ("c", "Pregnant women should take iron and folic acid.", ["@iron", "@pregnant"]),
   ("c", "Take 1 tablet every day.", ["1@tablet"]),
   ("c", "Continue every day until the baby is born.", ["@birth"]),
   ("o", "Take it with food to reduce stomach upset.", ["@food"], 2),
   ("o", "Black stool is normal with iron.", ["@stool"], 1),
   ("o", "It prevents anaemia and protects the baby.", [], 2)]),
 ("H13", H, "Vitamin A, 6 to 11 months", [
   ("c", "Give vitamin A to babies.", ["@vitamina"]),
   ("c", "Give one dose of 100000 IU.", ["100000"]),
   ("c", "This dose is for babies aged 6 to 11 months.", ["6", "11@months"]),
   ("o", "Get it free at the health centre.", ["@clinic"], 2),
   ("o", "Vitamin A protects eyes and fights infection.", [], 1)]),
 ("H14", H, "Vitamin A, 12 to 59 months", [
   ("c", "Give vitamin A to young children.", ["@vitamina"]),
   ("c", "Give 200000 IU per dose.", ["200000"]),
   ("c", "Repeat every 6 months.", ["6@months"]),
   ("c", "This is for children aged 12 to 59 months.", ["12", "59@months"]),
   ("o", "Get it free at the health centre.", ["@clinic"], 2),
   ("o", "Vitamin A protects eyes and fights infection.", [], 1)]),
 ("H15", H, "Deworming, children over 2", [
   ("c", "Deworm children with albendazole.", ["@albendazole"]),
   ("c", "Give 1 tablet of 400 mg, chewed.", ["1@tablet", "400@mg"]),
   ("c", "Repeat every 6 months.", ["6@months"]),
   ("c", "This dose is for children over 2 years.", ["2@years"]),
   ("o", "Children aged 1 to 2 years get half the dose.", ["@half"], 2),
   ("o", "Wash hands after the toilet to prevent worms.", ["@hands"], 2)]),
 ("H16", H, "Malaria prevention in pregnancy (SP)", [
   ("c", "Pregnant women should take SP to prevent malaria.", ["@sp", "@pregnant"]),
   ("c", "Take 3 tablets at once at the clinic.", ["3@tablet"]),
   ("c", "Start from 13 weeks of pregnancy.", ["13@weeks"]),
   ("c", "Repeat every month, at least 1 month apart.", ["1@months"]),
   ("o", "Get at least 3 doses before birth.", ["3"], 3),
   ("o", "Also sleep under a treated mosquito net.", ["@net"], 2)]),
 ("H17", H, "Pregnancy danger signs", [
   ("c", "Go to a health facility immediately if you are pregnant and have:", ["@facility"]),
   ("c", "bleeding from the vagina,", ["@bleeding"]),
   ("c", "severe headache or blurred vision,", ["@headache"]),
   ("c", "fever, or the baby moves less.", ["@fever"]),
   ("o", "Swelling of face or hands is also a danger sign.", ["@swelling"], 3),
   ("o", "Plan transport before labour.", ["@transport"], 2),
   ("o", "Do not wait for the next visit.", [], 1)]),
 ("H18", H, "Antenatal contacts", [
   ("c", "Pregnant women should attend antenatal care.", ["@pregnant"]),
   ("c", "Make the first visit before 12 weeks of pregnancy.", ["12@weeks"]),
   ("c", "Have at least 8 contacts before birth.", ["8"]),
   ("o", "Bring your antenatal card each time.", ["@card"], 2),
   ("o", "Tests can find problems early.", [], 1),
   ("o", "Ask about HIV testing at the first visit.", ["@hiv"], 2)]),
 ("H19", H, "Early and exclusive breastfeeding", [
   ("c", "Start breastfeeding within 1 hour of birth.", ["@breastfeed", "1@hours"]),
   ("c", "Give only breast milk, no water or other food.", ["@water"]),
   ("c", "Do this for the first 6 months.", ["6@months"]),
   ("o", "Feed day and night, at least 8 times in 24 hours.", ["8", "24@hours"], 2),
   ("o", "The first yellow milk protects the baby.", [], 2),
   ("o", "Continue breastfeeding up to 2 years.", ["2@years"], 2)]),
 ("H20", H, "Tetanus vaccine in pregnancy", [
   ("c", "Pregnant women need the tetanus (Td) vaccine.", ["@tetanus"]),
   ("c", "Get 2 doses in the first pregnancy.", ["2"]),
   ("c", "Space the doses at least 4 weeks apart.", ["4@weeks"]),
   ("o", "It protects the mother and newborn from tetanus.", [], 2),
   ("o", "Bring your card to check past doses.", ["@card"], 2)]),
 ("H21", H, "Insecticide-treated nets", [
   ("c", "Sleep under a treated mosquito net every night.", ["@net"]),
   ("c", "Children under 5 years must sleep under the net.", ["5@years"]),
   ("c", "Pregnant women must sleep under the net.", ["@pregnant"]),
   ("o", "Tuck the net under the mattress.", [], 1),
   ("o", "Repair holes in the net.", [], 2),
   ("o", "Get a free net at the health centre.", ["@clinic"], 2)]),
 ("H22", H, "Chlorine water treatment", [
   ("c", "Treat drinking water with chlorine.", ["@chlorine", "@water"]),
   ("c", "Add 1 cap of chlorine to 20 litres of water.", ["1", "20@litre"]),
   ("c", "Wait 30 minutes before drinking.", ["30@minutes"]),
   ("o", "Store water in a clean covered container.", [], 2),
   ("o", "If water is cloudy, filter through cloth first.", ["@cloth"], 2)]),
 ("H23", H, "Boiling drinking water", [
   ("c", "Boil drinking water before use.", ["@boil"]),
   ("c", "Keep it at a rolling boil for 1 minute.", ["1@minutes"]),
   ("c", "Let it cool covered and use within 24 hours.", ["24@hours"]),
   ("o", "Use a clean cup to take water out.", ["@cup"], 2),
   ("o", "Boiled water prevents cholera and typhoid.", [], 1)]),
 ("H24", H, "Measles vaccination", [
   ("c", "Children need the measles vaccine.", ["@measles"]),
   ("c", "Give the first dose at 9 months.", ["9@months"]),
   ("c", "Give the second dose at 18 months.", ["18@months"]),
   ("o", "The vaccine is free at the health centre.", ["@clinic"], 2),
   ("o", "Bring the child health card.", ["@card"], 2)]),
 ("H25", H, "Infant vaccines at 6, 10, 14 weeks", [
   ("c", "Babies need polio and pentavalent vaccines.", ["@polio"]),
   ("c", "Give doses at 6, 10 and 14 weeks of age.", ["6", "10", "14@weeks"]),
   ("o", "Mild fever after the vaccine is normal.", ["@fever"], 2),
   ("o", "Bring the child health card.", ["@card"], 2),
   ("o", "Vaccines are free.", [], 1)]),
 ("H26", H, "Umbilical cord care", [
   ("c", "Apply chlorhexidine to the baby's cord.", ["@chlorhexidine"]),
   ("c", "Apply once a day for 7 days.", ["7@days"]),
   ("c", "Go to a health facility if the cord is red or has pus.", ["@facility"]),
   ("o", "Keep the cord clean and dry.", [], 2),
   ("o", "Do not put anything else on the cord.", [], 2)]),
 ("H27", H, "TB treatment adherence", [
   ("c", "Take your TB medicine every day.", ["@tb"]),
   ("c", "Continue for 6 months.", ["6@months"]),
   ("c", "Do not stop even when you feel better.", []),
   ("o", "Cover your mouth when coughing.", ["@cough"], 2),
   ("o", "Family members should be tested for TB.", [], 2)]),
 ("H28", H, "HIV treatment adherence", [
   ("c", "Take your HIV medicine every day.", ["@hiv"]),
   ("c", "Take 1 tablet at the same time each day.", ["1@tablet"]),
   ("c", "Get a viral load test after 6 months.", ["6@months"]),
   ("o", "Do not share your medicine.", [], 2),
   ("o", "Ask the clinic before stopping.", ["@clinic"], 2)]),
 ("H29", H, "Handwashing", [
   ("c", "Wash hands with soap and water.", ["@soap", "@hands"]),
   ("c", "Rub for at least 20 seconds.", ["20@seconds"]),
   ("c", "Wash after the toilet and before eating.", ["@toilet"]),
   ("o", "Use a tippy tap to save water.", [], 1),
   ("o", "Handwashing prevents diarrhoea and cholera.", [], 2)]),
 ("H30", H, "Burn first aid", [
   ("c", "Cool a burn under clean running water.", ["@water"]),
   ("c", "Keep cooling for 20 minutes.", ["20@minutes"]),
   ("c", "Go to a health facility if the burn is larger than the palm.", ["@facility"]),
   ("o", "Do not apply butter, oil or toothpaste.", [], 3),
   ("o", "Cover with a clean cloth.", ["@cloth"], 2)]),
 # ---------------- AGRICULTURE ----------------
 ("A01", A, "Mancozeb on potato blight", [
   ("c", "For potato late blight, spray mancozeb.", ["@mancozeb", "@potato"]),
   ("c", "Mix 50 g in 20 litres of water.", ["50@g", "20@litre"]),
   ("c", "Spray every 7 days in wet weather.", ["7@days"]),
   ("c", "Do not harvest within 7 days of spraying.", ["7@days", "@harvest"]),
   ("o", "Wear gloves and a mask when spraying.", ["@gloves"], 3),
   ("o", "Start spraying before the disease appears.", [], 1)]),
 ("A02", A, "Metalaxyl-mancozeb on tomato", [
   ("c", "For tomato blight, spray metalaxyl-mancozeb.", ["@metalaxyl", "@tomato"]),
   ("c", "Mix 50 g in 20 litres of water.", ["50@g", "20@litre"]),
   ("c", "Spray every 14 days.", ["14@days"]),
   ("c", "Do not harvest within 7 days of spraying.", ["7@days", "@harvest"]),
   ("o", "Wear gloves and a mask when spraying.", ["@gloves"], 3),
   ("o", "Remove and burn infected leaves.", [], 2)]),
 ("A03", A, "Lambda-cyhalothrin on cabbage", [
   ("c", "For cabbage caterpillars, spray lambda-cyhalothrin.", ["@lambda", "@cabbage"]),
   ("c", "Mix 10 ml in 20 litres of water.", ["10@ml", "20@litre"]),
   ("c", "Repeat after 14 days if pests return.", ["14@days"]),
   ("c", "Do not harvest within 7 days of spraying.", ["7@days", "@harvest"]),
   ("o", "Wear gloves and a mask when spraying.", ["@gloves"], 3),
   ("o", "Spray early morning or evening.", [], 1)]),
 ("A04", A, "Cypermethrin on beans", [
   ("c", "For bean pests, spray cypermethrin.", ["@cypermethrin", "@beans"]),
   ("c", "Mix 15 ml in 20 litres of water.", ["15@ml", "20@litre"]),
   ("c", "Spray only when pests are seen.", []),
   ("c", "Do not harvest within 14 days of spraying.", ["14@days", "@harvest"]),
   ("o", "Wear gloves, mask and boots.", ["@gloves"], 3),
   ("o", "Keep children and animals away.", ["@children"], 2)]),
 ("A05", A, "Emamectin for fall armyworm", [
   ("c", "For fall armyworm in maize, spray emamectin benzoate.", ["@emamectin", "@maize"]),
   ("c", "Mix 10 g in 20 litres of water.", ["10@g", "20@litre"]),
   ("c", "Spray into the funnel of the plant.", ["@funnel"]),
   ("c", "Repeat after 7 days if larvae remain.", ["7@days"]),
   ("o", "Spray early morning or evening.", [], 2),
   ("o", "Wear gloves and a mask when spraying.", ["@gloves"], 3)]),
 ("A06", A, "Fall armyworm scouting", [
   ("c", "Check maize for fall armyworm.", ["@maize"]),
   ("c", "Check 2 times every week.", ["2@weeks"]),
   ("c", "Act if more than 20% of plants are damaged.", ["20@percent"]),
   ("o", "Look for holes and sawdust-like waste in the funnel.", ["@funnel"], 2),
   ("o", "Crush egg masses by hand.", [], 2),
   ("o", "Ask your extension officer before buying chemicals.", [], 1)]),
 ("A07", A, "Glyphosate weeding", [
   ("c", "To kill weeds before planting, spray glyphosate.", ["@glyphosate"]),
   ("c", "Mix 200 ml in 20 litres of water.", ["200@ml", "20@litre"]),
   ("c", "Wait 7 days after spraying before planting.", ["7@days"]),
   ("o", "Do not spray on crops.", [], 3),
   ("o", "Do not spray when windy.", ["@wind"], 2)]),
 ("A08", A, "Re-entry after spraying", [
   ("c", "After spraying pesticide, keep people out of the field.", ["@field"]),
   ("c", "Stay out for 24 hours.", ["24@hours"]),
   ("c", "Children and animals must also stay out.", ["@children"]),
   ("o", "Put a sign at the field edge.", [], 2),
   ("o", "Wash spray clothes separately.", [], 2)]),
 ("A09", A, "Protective equipment", [
   ("c", "When mixing or spraying pesticide, wear protection:", []),
   ("c", "gloves,", ["@gloves"]),
   ("c", "a face mask,", ["@mask"]),
   ("c", "and boots.", ["@boots"]),
   ("o", "Wash with soap after spraying.", ["@soap"], 3),
   ("o", "Do not eat, drink or smoke while spraying.", [], 2)]),
 ("A10", A, "Pesticide storage", [
   ("c", "Store pesticide locked away from children.", ["@children"]),
   ("c", "Keep it away from food.", ["@food"]),
   ("c", "Never use empty pesticide containers for water or food.", ["@container"]),
   ("o", "Keep it in the original labelled container.", ["@container"], 2),
   ("o", "Pierce and bury empty containers.", [], 2)]),
 ("A11", A, "Drying maize against aflatoxin", [
   ("c", "Dry maize well before storage to prevent aflatoxin.", ["@maize"]),
   ("c", "Dry until moisture is 13% or below.", ["13@percent"]),
   ("c", "Dry on a tarpaulin, not on bare ground.", ["@tarpaulin"]),
   ("o", "Store bags on pallets off the floor.", [], 2),
   ("o", "Sort out mouldy grains.", [], 2)]),
 ("A12", A, "Hermetic storage bags", [
   ("c", "Store dry grain in hermetic (PICS) bags.", ["@pics"]),
   ("c", "Tie each of the 3 layers separately.", ["3"]),
   ("c", "Grain can be stored for up to 12 months.", ["12@months"]),
   ("o", "Do not use chemicals with these bags.", [], 2),
   ("o", "Check bags for holes before use.", [], 2)]),
 ("A13", A, "Coffee berry borer", [
   ("c", "Control coffee berry borer by picking infested berries.", ["@coffee"]),
   ("c", "Pick every 2 weeks.", ["2@weeks"]),
   ("c", "Boil or bury the picked berries.", ["@boil"]),
   ("o", "Pick up fallen berries too.", [], 2),
   ("o", "Prune to open the tree to light.", [], 1)]),
 ("A14", A, "Banana bacterial wilt", [
   ("c", "Prevent banana wilt by removing the male bud.", ["@banana"]),
   ("c", "Use a forked stick, not a knife.", ["@stick"]),
   ("c", "Clean tools in 1 part bleach and 5 parts water.", ["1", "5@water"]),
   ("o", "Uproot and bury sick plants.", [], 3),
   ("o", "Use clean planting material.", [], 2)]),
 ("A15", A, "Cassava planting", [
   ("c", "Plant cassava cuttings from healthy plants.", ["@cassava"]),
   ("c", "Cut pieces 25 cm long.", ["25@cm"]),
   ("c", "Plant 1 m apart in each direction.", ["1@m"]),
   ("o", "Use varieties resistant to brown streak.", [], 2),
   ("o", "Weed in the first 3 months.", ["3@months"], 2)]),
 ("A16", A, "Maize planting spacing", [
   ("c", "Plant maize in rows.", ["@maize"]),
   ("c", "Leave 75 cm between rows.", ["75@cm"]),
   ("c", "Leave 60 cm between holes, with 2 seeds per hole.", ["60@cm", "2@seed"]),
   ("o", "Plant at the start of the rains.", ["@rain"], 2),
   ("o", "Use certified seed.", ["@seed"], 2)]),
 ("A17", A, "Fertiliser for maize", [
   ("c", "Apply DAP fertiliser at planting.", ["@dap"]),
   ("c", "Use 1 bottle top per hole.", ["1@bottletop"]),
   ("c", "Top dress with urea 6 weeks after planting.", ["@urea", "6@weeks"]),
   ("o", "Do not let fertiliser touch the seed.", ["@seed"], 3),
   ("o", "Apply urea when the soil is moist.", [], 2)]),
 ("A18", A, "Bean spacing", [
   ("c", "Plant beans in rows.", ["@beans"]),
   ("c", "Leave 50 cm between rows.", ["50@cm"]),
   ("c", "Leave 10 cm between seeds.", ["10@cm"]),
   ("o", "Weed twice before flowering.", [], 2),
   ("o", "Rotate beans with maize.", ["@maize"], 1)]),
 ("A19", A, "Tick control in cattle", [
   ("c", "Spray cattle against ticks with amitraz.", ["@amitraz", "@cattle"]),
   ("c", "Mix 20 ml in 10 litres of water.", ["20@ml", "10@litre"]),
   ("c", "Spray every 7 days.", ["7@days"]),
   ("o", "Spray the whole body including ears and tail.", [], 2),
   ("o", "Wear gloves when mixing.", ["@gloves"], 3)]),
 ("A20", A, "Newcastle vaccine for chickens", [
   ("c", "Vaccinate chickens against Newcastle disease.", ["@newcastle"]),
   ("c", "Put 1 drop in one eye of each bird.", ["1@drop"]),
   ("c", "Repeat every 3 months.", ["3@months"]),
   ("o", "Keep vaccine cool and out of the sun.", [], 2),
   ("o", "Use mixed vaccine within 2 hours.", ["2@hours"], 2)]),
 ("A21", A, "Deworming goats", [
   ("c", "Deworm goats with albendazole.", ["@albendazole", "@goats"]),
   ("c", "Give 10 ml for an adult goat.", ["10@ml"]),
   ("c", "Repeat every 3 months.", ["3@months"]),
   ("o", "Do not deworm in early pregnancy.", ["@pregnant"], 3),
   ("o", "Rotate grazing areas.", [], 1)]),
 ("A22", A, "Milk withdrawal after antibiotic", [
   ("c", "After an antibiotic injection, do not sell or drink the milk.", ["@milk"]),
   ("c", "Wait 7 days after the last injection.", ["7@days"]),
   ("c", "Throw the milk away during this time.", []),
   ("o", "Read the withdrawal time on the label.", [], 2),
   ("o", "Mark treated cows.", [], 1)]),
 ("A23", A, "Meat withdrawal after antibiotic", [
   ("c", "After an antibiotic injection, do not slaughter the animal.", ["@slaughter"]),
   ("c", "Wait 28 days after the last injection.", ["28@days"]),
   ("o", "Read the withdrawal time on the label.", [], 2),
   ("o", "Keep a record of treatments.", [], 2)]),
 ("A24", A, "Rice harvest drainage", [
   ("c", "Drain the rice field before harvest.", ["@rice"]),
   ("c", "Drain 2 weeks before harvest.", ["2@weeks"]),
   ("c", "Harvest when 80% of grains are yellow.", ["80@percent"]),
   ("o", "Dry harvested paddy on a tarpaulin.", ["@tarpaulin"], 2),
   ("o", "Late harvest causes grain loss.", [], 1)]),
 ("A25", A, "Copper on tomato", [
   ("c", "For tomato leaf disease, spray copper oxychloride.", ["@copper", "@tomato"]),
   ("c", "Mix 50 g in 20 litres of water.", ["50@g", "20@litre"]),
   ("c", "Spray every 7 days.", ["7@days"]),
   ("c", "Do not harvest within 3 days of spraying.", ["3@days", "@harvest"]),
   ("o", "Wash fruit before selling.", [], 2),
   ("o", "Wear gloves and a mask when spraying.", ["@gloves"], 3)]),
 ("A26", A, "Mixing pesticide safely", [
   ("c", "Mix pesticide outside, never in the house.", []),
   ("c", "Use the mix the same day.", []),
   ("c", "Never mix 2 pesticides together.", ["2"]),
   ("o", "Use clean water.", ["@water"], 1),
   ("o", "Measure with a marked cup, not a food cup.", ["@cup"], 2)]),
 ("A27", A, "Spray timing and weather", [
   ("c", "Do not spray if rain is expected within 6 hours.", ["@rain", "6@hours"]),
   ("c", "Do not spray in strong wind.", ["@wind"]),
   ("o", "Spray early morning or evening.", [], 2),
   ("o", "Bees are less active in the evening.", [], 1)]),
 ("A28", A, "Seed treatment", [
   ("c", "Treat bean seed before planting.", ["@beans", "@seed"]),
   ("c", "Use 10 g of seed dressing for 4 kg of seed.", ["10@g", "4@kg"]),
   ("c", "Never eat or feed treated seed.", ["@seed"]),
   ("o", "Wear gloves when treating seed.", ["@gloves"], 3),
   ("o", "Plant treated seed the same day.", [], 1)]),
 ("A29", A, "Coffee drying", [
   ("c", "Dry coffee cherries on a tarpaulin or raised rack.", ["@coffee", "@tarpaulin"]),
   ("c", "Dry until moisture is 12% or below.", ["12@percent"]),
   ("c", "Never dry coffee on bare ground.", []),
   ("o", "Cover at night and when it rains.", ["@rain"], 2),
   ("o", "Turn the cherries often.", [], 1)]),
 ("A30", A, "Pesticide on skin", [
   ("c", "If pesticide gets on skin, wash with soap and water.", ["@soap"]),
   ("c", "Wash for 15 minutes.", ["15@minutes"]),
   ("c", "Go to a health facility with the product label.", ["@facility"]),
   ("o", "Remove contaminated clothes.", [], 2),
   ("o", "Do not induce vomiting.", [], 2)]),
]

FALLBACK = {
    "health": {"en": "Ask your health worker for full instructions.",
               "sw": "Muulize mhudumu wa afya maelekezo kamili.",
               "lg": "Buuza omusawo akuwe ebiragiro byonna."},
    "agri": {"en": "Ask your extension officer before use.",
             "sw": "Muulize afisa ugani kabla ya kutumia.",
             "lg": "Buuza omukugu w'ebyobulimi nga tonnakozesa."},
}


def build():
    out = []
    for aid, dom, title, units in ADV:
        us = []
        for i, u in enumerate(units):
            role, text, checks = u[0], u[1], u[2]
            w = u[3] if len(u) > 3 else 0
            us.append({"id": f"u{i}", "text": text, "critical": role.startswith("c"),
                       "bundle": "B1" if role.startswith("c") else None,
                       "weight": w, "checks": checks})
        out.append({"id": aid, "domain": dom, "title": title, "units": us,
                    "fallback": FALLBACK[dom]})
    return out


if __name__ == "__main__":
    data = build()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    with open(os.path.join(root, "data", "advisories.json"), "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    nc = sum(u["critical"] for a in data for u in a["units"])
    no = sum(not u["critical"] for a in data for u in a["units"])
    print(len(data), "advisories,", nc, "critical units,", no, "optional units")
    import collections
    concepts = collections.Counter(c.split("@")[1] for a in data for u in a["units"] for c in u["checks"] if "@" in c)
    print(sorted(concepts))
